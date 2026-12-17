CREATE TABLE password_credential (
    user_id uuid NOT NULL,
    password_hash text NOT NULL,
    session_version bigint NOT NULL DEFAULT 1 CHECK (session_version > 0),
    is_instance_admin boolean NOT NULL DEFAULT false,
    updated_at timestamptz NOT NULL DEFAULT now()
);
