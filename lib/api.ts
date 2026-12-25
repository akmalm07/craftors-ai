export type Vector = [number, number, number];
export type MotionKeyframe = {seconds:number;offset:Vector;rotation:Vector};
export type MotionStudy = {component_id:string;kind:"animation";keyframes:MotionKeyframe[]} |
  {component_id:string;kind:"drop";height_mm:number;restitution:number};
export type MotionPose = {part:string;offset:Vector;rotation:Vector;reach:number};
export type Parameter = {key:string; label:string; value:number; minimum:number; maximum:number; step:number};
export type Component = {id:string; name:string; shape:string; material:string; color?:string|null; dimensions:Vector; position:Vector;
  rotation:Vector; catalog_id:string|null; dependencies:string[]; printable:boolean};
export type Connection = {component_a:string; pin_a:string; component_b:string; pin_b:string};
export type Design = {name:string; family:string; description:string; parameters:Parameter[]; requirements:string[];
  assumptions:string[]; mounts:boolean; ventilation:boolean; connector_side:string;
  graph:{components:Component[];connections:Connection[]};engineering?:{profile_id:string|null};motion_studies?:MotionStudy[]};
export type Statistics = {bounds:Vector; bed_fit:boolean; volume_mm3:number|null; solid_mass_g:number|null;
  material_g:number|null; overhang_pct:number; watertight:boolean; non_manifold_edges:number; open_edges:number;
  triangles:number; tolerance_mm:number};
/** A pin's position on a placed part and the direction a wire leaves it, in assembly millimetres. */
export type PinAnchor = {p:Vector;d:Vector};
export type Part = {id:string;name:string;position:Vector;rotation:Vector;color:string;formats:string[];
  reused:boolean;stats:Statistics;world_bounds?:[Vector,Vector];visual?:boolean;pins?:Record<string,PinAnchor[]>};
export type PreviewPart = Pick<Part,"id"|"name"|"position"|"rotation"|"color"|"world_bounds"|"visual"|"pins"> & {stats:Pick<Statistics,"bounds">;draftUrl?:string};
export type Draft = {token:string;frames:{sequence:number;action:string;part:PreviewPart;removed:boolean}[]};
export type Finding = {severity:string;message:string};
export type EngineeringFinding = Finding & {id:string;code:string;status:string;category:string;component_id?:string;
  actual?:unknown;expected?:unknown;unit?:string;source_url?:string;evidence?:string;manufacturer?:string;process?:string;suggested_fixes?:string[]};
export type Requirement = {id:string;status:string;text:string;category:string;comparison:"eq"|"gte"|"lte";
  parameter?:string|null;value?:string|number|null;source_message_id?:string|null};
export type VerificationSummary = {tests:number;passed:number;failed:number;unverified:number;ai_generated:number;
  computational_checks_passed:boolean;physical_tests_required:string[];
  iterations:{compile:number;status:string;failed:string[];operations:string[]}[]};
export type BoardBuild = {status:string;kicad_checked?:boolean;fabrication?:boolean;size_mm?:[number,number];layers?:number;
  tracks?:number;vias?:number;parts?:number;files:string[]};
export type EngineeringReport = {status:string;builds?:{pcb?:BoardBuild};findings:EngineeringFinding[];compatibility:{profile_id:string;status:string}[];
  verified_revision_id?:string;verification?:VerificationSummary};
export type VerificationResult = {id:string;kind:string;title:string;origin:string;status:string;message:string;
  component_id?:string|null;feature?:string|null;actual?:unknown;expected?:unknown;unit?:string|null;
  drop_height_mm?:number;energy_j?:number;load_n?:number;stress_mpa?:number;deflection_mm?:number;ip_code?:string;
  average_ma?:number;runtime_h?:number|null;rise_c?:number;dissipation_w?:number};
export type ProductionTest = {id:string;group:string;title:string;status:string;message:string;evidence:string};
export type ConfidenceArea = {key:string;title:string;weight:number;credit:number;points:number;
  status:"PASS"|"FAIL"|"PENDING";detail:string;meaning:string;items:string[]};
export type Confidence = {level:"Not ready"|"Low"|"Moderate"|"High";score:number;summary:string;areas:ConfidenceArea[];
  blockers:string[];next_steps:string[];basis:string};
export type ProductionRelease = {confidence?:Confidence|null;id:string;project_id:string;revision_id:string;status:"draft"|"released"|"superseded";
  created_at:string;documents:{path:string;sha256:string;bytes:number;kind:string;supplier:string|null}[];
  tests:ProductionTest[];counts:Record<"PASS"|"FAIL"|"PENDING"|"NOT_APPLICABLE",number>;
  physical_required:{id:string;characteristic:string;method:string;acceptance:string;sample_size:number;destructive:boolean}[];
  physical:{id:string;result:string;tester:string;date:string}[];approval:{approver:string}|null;
  signatures:{supplier_id:string;signed_by:string;customer_signed_by:string;nda_sha256:string;date:string}[];
  inputs:{purpose?:"first_article"|"production";buyer:{name:string;address:string};suppliers:{id:string;name:string;kind:string}[]}};
export type BOM = {part:string;material:string;quantity:number;catalog_id:string|null;provenance:string};
export type Summary = {id:string;parent_id:string|null;created_at:string;instruction:string;provider:string;
  model:string|null;usage:Record<string,number>};
export type Revision = Summary & {design:Design;manifest:{engine:string;components:Part[];exports:string[];
  checks:Finding[];bom:BOM[];engineering_report?:EngineeringReport;verification?:VerificationResult[]};operations:Operation[]};
export type LibraryHit = {document_id:string;revision_id:string;project_id:string;title:string;family:string;
  verified:boolean;unit_cost_usd:number|null;score:number;bm25:number;cosine:number;embedding_model:string;
  hardware:string[]|null;materials:string[]|null;device:{id:string;name:string}|null;printed_material_g:number|null;
  source?:{title:string;url:string;license:string;license_url:string;copyright:string;retrieved:string;modified:boolean}|null};
export type ModuleEntry = {id:string;kind:string;title:string;summary:string;host_wall_min_mm:number;envelope_mm:Vector;
  parts:string[];cuts_host:boolean;verified:boolean;rules:{rule:string;value:number;limit:string;unit:string;pass:boolean}[];
  tests:{id:string;kind:string;title:string}[];score?:number};
export type CompareSide = {revision_id:string;project_id:string;title:string;family:string;verified:boolean;
  size_mm:Vector|null;parts:number;printed_parts:number;materials:string[]|null;hardware:string[]|null;modules:string[];
  printed_material_g:number|null;estimated_material_cost_usd:number|null;tests_passed:number;tests:number;
  collisions:number|null;physical_tests_required:string[]};
export type LibraryComparison = {a:CompareSide;b:CompareSide;differences:string[]};
export type Project = {id:string;name:string;description:string;example:string|null;updated_at:string;head_id:string|null};
export type Detail = Project & {revision:Revision|null;history:Summary[];
  messages:{id:string;role:string;content:string}[];active_job:Job|null;latest_job?:Job|null};
export type Catalog = {id:string;name:string;category:string;dimensions:Vector;pins:Record<string,number|null>;
  mounting_points:[number,number][];connectors:{label:string;at:Vector}[];color:string;provenance:string};
export type Approval = {id:string;summary?:string|null;parts:{id:string;name:string;changes:string[]}[];configuration:string[];added:string[]};
export type Job = {id:string;status:"queued"|"running"|"awaiting_approval"|"completed"|"failed"|"cancelled";stage:string;error:string|null;
  revision_id:string|null;events:{stage:string;status:string;message:string|null;at:string}[];report?:EngineeringReport|null;approval?:Approval|null;
  draft?:Draft|null;plan_summary?:string|null};
export type Operation = {tool:string;[key:string]:unknown};
export type Account = {id:string;email:string|null;settings:Partial<Preferences>;plan?:string;email_verified?:boolean};
export type Budget = {plan:string;plan_name:string;phase:"build"|"finish"|"exhausted";used:number;allowance:number;
  finish_reserve:number;build_left:number;finish_left:number;daily:boolean;resets_at:string|null;projects:number;
  prototypes_per_month:number;prototypes_left:number};
export type PlanInfo = {key:string;name:string;price_usd_month:number;tokens:number;finish_tokens:number;projects:number;
  prototypes_per_month:number;daily:boolean;purchasable:boolean};
export type AccountState = Account & {email_verified:boolean;google:boolean;phone:string|null;phone_verified:boolean;
  plan:string;plan_status:string;plan_renews_at:string|null;billing_portal:boolean;budget:Budget};
export type AccountInfo = {account:AccountState|null;plans:PlanInfo[];integrations:{billing:boolean;google:boolean;sms:boolean}};
export type LimitOption = "finish"|"wait"|"upgrade"|"create_account";
export type LimitDetail = {code:string;message:string;options:LimitOption[];budget?:Budget};
/** An API error that keeps the structured detail of plan and budget limits (HTTP 402). */
export class ApiError extends Error {
  constructor(message:string, public status:number, public limit:LimitDetail|null=null){super(message);}
}
export type Preferences = {provider:string;model:string|null;units:"mm"|"in";appearance:"graphite"|"high-contrast"};
export type Session = {user:Account|null;providers:{name:string;model:string;configured:boolean}[];default_provider:string};
export type PrintSettings = {orientation:Vector;bed:Vector;layer:number;infill:number;nozzle:number;wall:number;material:string};

export async function api<T>(path:string, init?:RequestInit):Promise<T> {
  const response=await fetch(`/api${path}`, {cache:"no-store",...init});
  if (!response.ok) {
    const json = await response.json().catch(()=>null);
    const detail = json?.detail;
    if (detail && typeof detail==="object" && !Array.isArray(detail) && typeof detail.code==="string")
      throw new ApiError(detail.message, response.status, detail as LimitDetail);
    throw new ApiError(typeof detail==="string" ? detail : Array.isArray(detail)
      ? detail.map((error:{msg:string})=>error.msg).join(" · ") : `Request failed (${response.status})`, response.status);
  }
  return response.json() as Promise<T>;
}
export const json=(data:unknown, method="POST"):RequestInit=>({
  method,headers:{"Content-Type":"application/json"},body:JSON.stringify(data),
});
export const asset=(project:string, revision:string, part:string, format:string, download=false)=>
  `/api/projects/${project}/revisions/${revision}/assets/${part}/${format}${download?"?download=true":""}`;
export const docs=(project:string, revision:string, format:"csv"|"json")=>
  `/api/projects/${project}/revisions/${revision}/documentation/${format}`;
export const guest=()=>api<Account>("/auth/guest",{method:"POST"});
export const materials=["PLA","PETG","ABS","TPU","PA12","Resin","Stainless Steel","Aluminum","Carbon Fiber"] as const;
export const defaults:Preferences={provider:"openai",model:null,units:"mm",appearance:"graphite"};
export const terminal=(status:Job["status"])=>status==="completed" || status==="failed" || status==="cancelled";
export const tokens=(value:number)=>value>=1_000_000?`${(value/1_000_000).toFixed(value%1_000_000?1:0)}M`:
  value>=1000?`${Math.round(value/1000)}k`:String(value);
