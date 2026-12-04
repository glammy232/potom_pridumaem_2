export function newestTimelineFirst(a:{date:string;revision:number;phase:number;sequence:number},b:{date:string;revision:number;phase:number;sequence:number}) {
 return Date.parse(b.date)-Date.parse(a.date)||b.revision-a.revision||b.phase-a.phase||b.sequence-a.sequence;
}
