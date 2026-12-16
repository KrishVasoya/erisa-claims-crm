import {useMutation,useQuery} from '@tanstack/react-query';
import {api} from './api';
import {useAuth} from './auth';

const money=(value:string)=>`$${value.replace(/\B(?=(\d{3})+(?!\d))/g, ',')}`;

export function AIProse({kind,token,claimId,asOf}:{kind:'claim'|'dashboard';token:string;claimId?:string;asOf?:string}) {
 const claim=kind==='claim';
 const request=useMutation({mutationFn:()=>claim?api.claimSummary(token,claimId!):api.dashboardNarrative(token,asOf!)});
 return <section className="panel ai-panel" aria-label={claim?'Claim AI summary':'Dashboard AI narrative'}>
  <div className="panel-title"><div><h2>{claim?'AI-generated claim summary':'AI-generated narrative'}</h2><p>{claim?'Generated from claim history and authoritative application facts. Verify before relying on it.':'Generated from the dashboard figures above. Verify important conclusions.'}</p></div></div>
  <button className="secondary" disabled={request.isPending} onClick={()=>request.mutate()}>{request.isPending?'Generating…':claim?'Generate AI summary':'Generate AI narrative'}</button>
  {request.isPending&&<p role="status">Generating AI {claim?'summary':'narrative'}…</p>}
  {request.isError&&<p role="alert" className="error">{claim?'AI summary is unavailable. Claim facts are still available.':'AI narrative is unavailable. Dashboard figures are still available.'}</p>}
  {request.isSuccess&&<p className="ai-text">{request.data.generated_text}</p>}
 </section>;
}

export function Dashboard(){
 const {token}=useAuth();
 const query=useQuery({queryKey:['dashboard'],queryFn:()=>api.dashboard(token!)});
 const data=query.data;
 const max=Math.max(0,...(data?.recovery_over_time.map(x=>Number(x.recovered_amount))||[]));
 return <><div className="page-heading"><div><p className="eyebrow">RECOVERY OPERATIONS</p><h1>Dashboard</h1><p className="muted">Accepted payments and recovery across your workspace.</p></div>{data&&<span className="count">As of {data.as_of}</span>}</div>
 {query.isLoading&&<p role="status">Loading dashboard…</p>}{query.isError&&<p role="alert" className="error">The dashboard could not be loaded.</p>}
 {data&&<><section className="dashboard-kpis" aria-label="Recovery totals"><div><span>Recovered this month</span><strong>{money(data.this_month)}</strong></div><div><span>Total recovered</span><strong>{money(data.total_recovered)}</strong></div><div><span>Accepted payment count</span><strong>{data.accepted_payment_count}</strong></div></section>
 <section className="panel"><h2>Monthly recovery</h2><p className="muted">Accepted payments over time</p>{data.recovery_over_time.length?<div className="trend" aria-label="Monthly recovery"><div className="trend-bars">{data.recovery_over_time.map(item=><div className="trend-item" key={item.month}><span>{money(item.recovered_amount)}</span><div className="trend-track" aria-hidden="true"><div className="trend-bar" style={{height:`${max?Number(item.recovered_amount)/max*100:0}%`}}/></div><strong>{item.month}</strong></div>)}</div><p className="muted">Bars start at $0.00.</p></div>:<p className="muted">No recovery recorded yet.</p>}</section>
 <div className="dashboard-grid"><section className="panel"><h2>Recovery by hospital</h2>{data.recovery_by_hospital.length?<div className="table-wrap"><table><thead><tr><th>Hospital</th><th>Account ID</th><th>Recovered</th></tr></thead><tbody>{data.recovery_by_hospital.map(x=><tr key={x.account_id}><td>{x.hospital_name}</td><td>{x.account_id}</td><td className="number">{money(x.recovered_amount)}</td></tr>)}</tbody></table></div>:<p className="muted">No recovery recorded yet.</p>}</section><section className="panel"><h2>Recovery by payer</h2>{data.recovery_by_payer.length?<div className="table-wrap"><table><thead><tr><th>Payer</th><th>Recovered</th></tr></thead><tbody>{data.recovery_by_payer.map(x=><tr key={x.payer_id??'unknown'}><td>{x.payer_name||'Unknown'}</td><td className="number">{money(x.recovered_amount)}</td></tr>)}</tbody></table></div>:<p className="muted">No recovery recorded yet.</p>}</section></div>
 <AIProse kind="dashboard" token={token!} asOf={data.as_of}/></>}
 </>;
}
