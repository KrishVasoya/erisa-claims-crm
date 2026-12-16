export type Analyst = {id:string; email:string; display_name:string};
export type Summary = {claim_id:string;claim_number:string;account_id:string;hospital_name:string;payer_name:string|null;workflow_status:string;workflow_revision:number;appeal_deadline:string|null;expected_amount:string|null;recovered_amount:string|null;outstanding_amount:string|null;review_reason:string|null};
export type QueueItem = Summary & {deadline_state:string;days_remaining:number|null};
export type Revision = {revision:number;activity_type:string;note:string;activity_date:string;actor_label:string;actor_kind:string;correction_reason:string|null;created_at:string};
export type Activity = Revision & {activity_id:string;corrected:boolean};
export type Detail = {claim:Summary;source_status:string|null;deadline_validity:string;denial_reason:string|null;financially_paid:boolean|null;payments:{payment_date:string;reference:string;amount:string;state:string}[];activities:Activity[];workflow_history:{previous_status:string;new_status:string;actor:string;reason:string|null;created_at:string}[];review_indicators:string[]};
export type ActivityInput = {activity_type:string;activity_date:string;note:string};
export type DashboardData = {as_of:string;this_month:string;total_recovered:string;accepted_payment_count:number;recovery_over_time:{month:string;recovered_amount:string}[];recovery_by_hospital:{account_id:string;hospital_name:string;recovered_amount:string}[];recovery_by_payer:{payer_id:string|null;payer_name:string;recovered_amount:string}[]};
export type AIResponse = {generated_text:string;generated_by_ai:boolean;authoritative_facts:unknown};
export type ImportRun = {id:string;file_type:string;filename:string;status:string;started_at:string;analyst:string|null;total:number;accepted:number;duplicates:number;warnings:number;conflicts:number;rejected:number};
export type ImportResult = ImportRun & {issues:{row_number:number;outcome:string;issues:string[]}[];error:string|null};
export class ApiError extends Error { constructor(public status:number, message:string){super(message)} }
const base = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/$/,'');
let onUnauthorized: (()=>void)|undefined;
export function setUnauthorizedHandler(handler:()=>void){onUnauthorized=handler}
async function request<T>(path:string, token?:string, options:RequestInit={}):Promise<T>{
 let response:Response;
 try { response=await fetch(`${base}${path}`,{...options,headers:{...(options.body && !(options.body instanceof FormData)?{'Content-Type':'application/json'}:{}),...(token?{Authorization:`Bearer ${token}`}:{})}}); }
 catch {throw new ApiError(0,'Unable to reach the server. Check your connection.');}
 if(!response.ok && path==='/imports' && response.status!==401){const details:Record<number,string>={400:'Choose a valid, nonempty CSV file and supported file type.',413:'The file is too large.'};throw new ApiError(response.status,details[response.status]||'The import could not be completed.');}
 if(!response.ok){if(response.status===401 && token) onUnauthorized?.(); throw new ApiError(response.status,response.status===401?'Your session has ended. Please sign in again.':response.status===409?'This record changed. Refresh and try again.':'The request could not be completed.');}
 return response.json() as Promise<T>;
}
const post = (body:unknown):RequestInit=>({method:'POST',body:JSON.stringify(body)});
export const api={
 login:(email:string,password:string)=>request<{access_token:string}>('/auth/login',undefined,post({email,password})),
 me:(t:string)=>request<Analyst>('/auth/me',t),
 importHistory:(t:string)=>request<ImportRun[]>('/imports',t),
 importFile:(t:string,type:string,file:File)=>{const body=new FormData();body.append('file_type',type);body.append('file',file);return request<ImportResult>('/imports',t,{method:'POST',body})},
 dashboard:(t:string)=>request<DashboardData>('/dashboard/recovery',t),
 dashboardNarrative:(t:string,asOf:string)=>request<AIResponse>(`/dashboard/ai-narrative?as_of=${encodeURIComponent(asOf)}`,t,post({})),
 claimSummary:(t:string,id:string)=>request<AIResponse>(`/claims/${id}/ai-summary`,t,post({})),
 queue:(t:string)=>request<QueueItem[]>('/claims/work-today',t),
 claims:(t:string,params:URLSearchParams)=>request<{items:Summary[];total:number;page:number;page_size:number}>(`/claims?${params}`,t),
 detail:(t:string,id:string)=>request<Detail>(`/claims/${id}`,t),
 revisions:(t:string,id:string)=>request<Revision[]>(`/activities/${id}/revisions`,t),
 activity:(t:string,id:string,body:ActivityInput)=>request<Activity>(`/claims/${id}/activities`,t,post(body)),
 correct:(t:string,id:string,body:ActivityInput & {expected_revision:number;correction_reason:string})=>request<Activity>(`/activities/${id}/corrections`,t,post(body)),
 status:(t:string,id:string,body:{new_status:string;expected_revision:number;reason?:string})=>request(`/claims/${id}/status`,t,post(body)),
};
