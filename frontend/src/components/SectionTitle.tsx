import {ReactNode} from 'react';
export default function SectionTitle({eyebrow,title,children}:{eyebrow:string;title:string;children?:ReactNode}){return <div className="section-title"><div><span className="eyebrow">{eyebrow}</span><h2>{title}</h2></div>{children}</div>}
