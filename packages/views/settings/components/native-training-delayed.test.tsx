import {act,fireEvent,screen} from "@testing-library/react";
import {afterEach,expect,it,vi} from "vitest";
import {renderWithI18n} from "../../test/i18n";
import {NativeTraining} from "./native-training";
import {sessionMarker} from "../../board/components/use-private-review";
const state=vi.hoisted(()=>({user:{id:"Alpha"} as {id:string}|undefined}));
vi.mock("@multica/core/auth",()=>({useAuthStore:(select:(s:typeof state)=>unknown)=>select(state)}));
afterEach(()=>{vi.useRealTimers();vi.unstubAllGlobals()});
for(const mode of ["user","workspace","signout"])for(const status of [200,403])it(mode+" delayed PUT "+status,async()=>{
 state.user={id:"Alpha"};
 document.cookie="multica_csrf_session=fixed; path=/";
 expect(sessionMarker()).toBe("multica_csrf_session=fixed");
 const calls:string[]=[];
 let release!:()=>void;
 vi.stubGlobal("fetch",async(_:string,o:RequestInit)=>{
  const h=new Headers(o.headers);
  calls.push([o.method||"GET",h.get("X-Member-Viewer"),h.get("X-Workspace-ID")].join("/"));
  if(o.method==="PUT"){await new Promise<void>(r=>release=r);return Response.json(JSON.parse(String(o.body)),{status})}
  const old=calls.length===1;
  return Response.json({revision:1,plan:{role:old?"OldPlan":"NewPlan"},feedback:[{text:old?"OldHistory":"NewHistory",created_at:"2026-01-01T00:00"}]});
 });
 const view=renderWithI18n(<NativeTraining workspaceId="A"/>,{locale:"en"});
 fireEvent.change(await screen.findByRole("textbox"),{target:{value:"OldDraft"}});
 fireEvent.click(screen.getByText("Submit feedback"));
 if(mode==="signout")state.user=undefined;
 if(mode==="user")state.user={id:"Beta"};
 view.rerender(<NativeTraining workspaceId={mode==="workspace"?"B":"A"}/>);
 if(mode!=="signout")fireEvent.change(await screen.findByRole("textbox"),{target:{value:"NewDraft"}});
 await act(async()=>release());
 for(const s of ["OldPlan","OldHistory","OldDraft"])expect(view.container.innerHTML).not.toContain(s);
 if(mode==="signout")expect(view.container.innerHTML).toBe("");
 else {expect(screen.getByDisplayValue("NewDraft")).toBeTruthy();expect(screen.getByText("NewPlan")).toBeTruthy()}
 expect(calls).toEqual(["GET/Alpha/A","PUT/Alpha/A",...(mode==="signout"?[]:[mode==="user"?"GET/Beta/A":"GET/Alpha/B"])]);
});
