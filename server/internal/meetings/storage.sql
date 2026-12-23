-- Opt-in rehearsal only. No public grants or changes to current application routing.
BEGIN;
CREATE TABLE pi_meeting (
    workspace_id uuid NOT NULL,
    id uuid NOT NULL,
    organizer_id uuid NOT NULL,
    meeting_day date NOT NULL,
    starts_at time NOT NULL CHECK (starts_at < time '24:00' AND extract(second FROM starts_at) = 0),
    ends_at time CHECK (ends_at > starts_at AND ends_at < time '24:00' AND extract(second FROM ends_at) = 0),
    title text NOT NULL CHECK (length(btrim(title)) BETWEEN 1 AND 160),
    location text NOT NULL,
    url text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('personal', 'team', 'project')),
    project_id uuid,
    participant_ids uuid[] NOT NULL,
    issue_ids uuid[] NOT NULL,
    content jsonb NOT NULL CHECK (jsonb_typeof(content) = 'object'),
    revision bigint NOT NULL CHECK (revision > 0),
    PRIMARY KEY (workspace_id, id),
    CHECK ((kind = 'project') = (project_id IS NOT NULL)),
    CHECK (cardinality(participant_ids) <= 100 AND array_position(participant_ids, NULL) IS NULL),
    CHECK (cardinality(issue_ids) <= 10 AND array_position(issue_ids, NULL) IS NULL)
);

-- Member scope is checked by the caller of this helper.
CREATE FUNCTION pi_project_visible(ws uuid, viewer uuid, target uuid)
RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT EXISTS (
        SELECT FROM project p WHERE p.id = target AND p.workspace_id = ws
        AND (p.visibility = 'workspace' OR (p.visibility = 'private' AND EXISTS (
            SELECT FROM project_member pm WHERE pm.project_id = p.id AND pm.workspace_id = ws
            AND pm.user_id = viewer
        )))
    )
$$;

CREATE FUNCTION pi_meeting_visible(m pi_meeting, viewer uuid)
RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT EXISTS (SELECT FROM member u WHERE u.workspace_id = m.workspace_id
                   AND u.user_id = viewer AND u.role IN ('owner', 'admin', 'member'))
    AND CASE m.kind
        WHEN 'personal' THEN m.organizer_id = viewer
        WHEN 'team' THEN m.organizer_id = viewer OR viewer = ANY(m.participant_ids)
        WHEN 'project' THEN pi_project_visible(m.workspace_id, viewer, m.project_id)
        ELSE false END
$$;

CREATE FUNCTION pi_meeting_day(ws uuid, viewer uuid, target_day date)
RETURNS SETOF jsonb LANGUAGE sql STABLE AS $$
    SELECT jsonb_build_object(
        'id', m.id, 'day', m.meeting_day, 'start', to_char(m.starts_at, 'HH24:MI'),
        'end', coalesce(to_char(m.ends_at, 'HH24:MI'), ''), 'title', m.title,
        'location', m.location, 'url', m.url, 'kind', m.kind,
        'minutes', coalesce(m.content->>'minutes', ''),
        'agenda', coalesce(m.content->>'agenda', ''),
        'preparation', coalesce(m.content->>'preparation', ''),
        'materials_url', coalesce(m.content->>'materials_url', ''),
        'minutes_url', coalesce(m.content->>'minutes_url', ''),
        'organizer', coalesce((SELECT u.name FROM "user" u JOIN member a ON a.user_id=u.id
                               WHERE a.workspace_id=ws AND u.id=m.organizer_id), ''),
        'participants', ARRAY(SELECT u.name FROM unnest(m.participant_ids) WITH ORDINALITY t(id, ord)
                              JOIN member a ON a.workspace_id=ws AND a.user_id=t.id
                              JOIN "user" u ON u.id=t.id ORDER BY t.ord),
        'project', coalesce((SELECT title FROM project WHERE workspace_id=ws AND id=m.project_id), ''),
        'tasks', links.items
    ) || CASE WHEN m.organizer_id = viewer THEN
        jsonb_build_object('revision', m.revision, 'project_id', coalesce(m.project_id::text,''),
                           'can_change_tasks', jsonb_array_length(links.items) = cardinality(m.issue_ids))
        ELSE '{}'::jsonb END
    FROM pi_meeting m
    CROSS JOIN LATERAL (
        SELECT coalesce(jsonb_agg(jsonb_build_object('id', i.id, 'title', i.title)
                                  ORDER BY t.ord), '[]'::jsonb) AS items
        FROM unnest(m.issue_ids) WITH ORDINALITY t(id, ord)
        JOIN issue i ON i.id = t.id AND i.workspace_id = ws
        WHERE i.project_id IS NULL OR pi_project_visible(ws, viewer, i.project_id)
    ) links
    WHERE m.workspace_id = ws AND m.meeting_day = target_day AND pi_meeting_visible(m, viewer)
    ORDER BY m.starts_at, m.id
$$;

CREATE FUNCTION pi_meeting_minutes(ws uuid, viewer uuid, target uuid, expected bigint, notes text, links uuid[] DEFAULT NULL)
RETURNS bigint LANGUAGE plpgsql AS $$
DECLARE updated bigint;
BEGIN
    IF notes IS NULL OR length(notes) > 2400 THEN RAISE EXCEPTION 'Invalid minutes'; END IF;
    UPDATE pi_meeting m SET issue_ids=coalesce(links,m.issue_ids), content = jsonb_set(content, '{minutes}', to_jsonb(notes)),
                            revision = revision + 1
    WHERE m.workspace_id = ws AND m.id = target AND m.organizer_id = viewer
      AND m.revision = expected AND pi_meeting_visible(m, viewer)
      AND (links IS NULL OR NOT EXISTS (
          SELECT FROM unnest(m.issue_ids || links) t(id)
          WHERE NOT EXISTS (SELECT FROM issue i WHERE i.workspace_id=ws AND i.id=t.id
              AND (i.project_id IS NULL OR pi_project_visible(ws,viewer,i.project_id)))
      ))
    RETURNING m.revision INTO updated;
    IF NOT FOUND THEN RAISE EXCEPTION 'Meeting unavailable or changed'; END IF;
    RETURN updated;
END
$$;

CREATE FUNCTION pi_meeting_import(ws uuid, batch jsonb)
RETURNS integer LANGUAGE plpgsql AS $$
DECLARE added integer;
BEGIN
    IF batch IS NULL OR jsonb_typeof(batch) <> 'array'
       OR NOT EXISTS (SELECT FROM workspace WHERE id = ws) THEN
        RAISE EXCEPTION 'Invalid meeting import';
    END IF;
    IF EXISTS (SELECT FROM jsonb_populate_recordset(NULL::pi_meeting, batch) r
               GROUP BY r.id HAVING count(*) > 1) THEN
        RAISE EXCEPTION 'Ambiguous meeting ID';
    END IF;
    IF EXISTS (
        SELECT FROM jsonb_populate_recordset(NULL::pi_meeting, batch) r
        WHERE r.workspace_id IS DISTINCT FROM ws
           OR NOT EXISTS (SELECT FROM member WHERE workspace_id = ws AND user_id = r.organizer_id)
           OR (r.project_id IS NOT NULL AND NOT EXISTS (
                SELECT FROM project WHERE workspace_id = ws AND id = r.project_id))
           OR EXISTS (SELECT FROM issue WHERE id = ANY(r.issue_ids) AND workspace_id <> ws)
           OR EXISTS (SELECT FROM unnest(r.participant_ids) v WHERE NOT EXISTS (
                SELECT FROM member WHERE workspace_id = ws AND user_id = v))
    ) THEN RAISE EXCEPTION 'Invalid meeting scope'; END IF;
    LOCK TABLE pi_meeting IN SHARE ROW EXCLUSIVE MODE;
    INSERT INTO pi_meeting SELECT * FROM jsonb_populate_recordset(NULL::pi_meeting, batch)
    ON CONFLICT (workspace_id, id) DO NOTHING;
    GET DIAGNOSTICS added = ROW_COUNT;
    IF EXISTS (SELECT FROM jsonb_populate_recordset(NULL::pi_meeting, batch) r
               JOIN pi_meeting m USING (workspace_id, id) WHERE m IS DISTINCT FROM r) THEN
        RAISE EXCEPTION 'Meeting import conflicts with stored data';
    END IF;
    RETURN added;
END
$$;

REVOKE ALL ON pi_meeting FROM PUBLIC;
REVOKE ALL ON FUNCTION pi_meeting_import(uuid,jsonb), pi_project_visible(uuid,uuid,uuid),
    pi_meeting_visible(pi_meeting,uuid), pi_meeting_day(uuid,uuid,date),
    pi_meeting_minutes(uuid,uuid,uuid,bigint,text,uuid[]) FROM PUBLIC;
COMMIT;
