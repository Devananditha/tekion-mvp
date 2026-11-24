import {ReactNode} from 'react';
export default function StatCard({label,value,sub,icon,tone='navy'}:{label:string;value:string;sub:string;icon:ReactNode;tone?:string}){
 return <div className="stat-card"><div className={`stat-icon ${tone}`}>{icon}</div><div className="stat-copy"><span>{label}</span><strong>{value}</strong><small>{sub}</small></div></div>
}
