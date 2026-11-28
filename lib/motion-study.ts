import type {MotionPose, MotionStudy, Part, Vector} from "./api";

const gravity=9810; // mm/s²
const still:Vector=[0,0,0];

type Playback = {duration:number; pose:(time:number)=>MotionPose; contact?:{name:string;seconds:number;speed:number}};

export function playbackFor(study:MotionStudy, parts:Part[]):Playback|string {
  if (study.kind==="animation") {
    const frames=study.keyframes;
    const last=frames.at(-1);
    if (!last || frames.length<2 || last.seconds>30 ||
      frames.some((frame,i)=>!Number.isFinite(frame.seconds) || (i>0&&frame.seconds<=frames[i-1].seconds) ||
        [...frame.offset,...frame.rotation].some(value=>!Number.isFinite(value)))) {
      return "Enter a valid pose and a time between the adjacent keyframes.";
    }
    const reach=Math.max(...frames.map(frame=>Math.hypot(...frame.offset)));
    return {duration:last.seconds,pose:time=>{
      const next=frames.findIndex(frame=>frame.seconds>=time);
      const upper=next>0?frames[next]:next===0?frames[1]:last;
      const lower=frames[frames.indexOf(upper)-1];
      const weight=Math.max(0,Math.min(1,(time-lower.seconds)/(upper.seconds-lower.seconds)));
      const between=(a:Vector,b:Vector)=>a.map((value,i)=>value+(b[i]-value)*weight) as Vector;
      return {part:study.component_id,offset:between(lower.offset,upper.offset),rotation:between(lower.rotation,upper.rotation),reach};
    }};
  }

  if (!Number.isFinite(study.height_mm) || !Number.isFinite(study.restitution) ||
    study.height_mm<1 || study.height_mm>1000 || study.restitution<0 || study.restitution>.9) {
    return "Enter a lift of 1–1000 mm and restitution of 0–0.9.";
  }
  const moving=parts.find(part=>part.id===study.component_id);
  if (!moving?.world_bounds || parts.some(part=>!part.world_bounds)) {
    return "Save the study to update this legacy revision’s collision bounds.";
  }
  const [low,high]=moving.world_bounds;
  const bottom=low[2]+study.height_mm;
  const top=high[2]+study.height_mm;
  if (bottom<=0) return "Raise the starting height above the ground plane.";
  let support=0;
  let name="Ground plane";
  for (const part of parts) {
    if (part.id===moving.id || !part.world_bounds) continue;
    const [obstacleLow,obstacleHigh]=part.world_bounds;
    if ([0,1].some(axis=>Math.min(high[axis],obstacleHigh[axis])<=Math.max(low[axis],obstacleLow[axis]))) continue;
    if (obstacleLow[2]<top && obstacleHigh[2]>bottom) return `The raised part overlaps ${part.name}. Adjust the starting height.`;
    if (obstacleHigh[2]<=bottom && obstacleHigh[2]>support) {
      support=obstacleHigh[2];
      name=part.name;
    }
  }
  const impactTime=Math.sqrt(2*(bottom-support)/gravity);
  const impactSpeed=impactTime*gravity;
  const bounces:{start:number;duration:number;speed:number}[]=[];
  let duration=impactTime;
  for (let speed=impactSpeed*study.restitution; speed>=20 && bounces.length<50; speed*=study.restitution) {
    const period=2*speed/gravity;
    bounces.push({start:duration,duration:period,speed});
    duration+=period;
  }
  const reach=Math.max(study.height_mm,Math.abs(low[2]-support));
  return {duration:Math.max(.25,duration),contact:{name,seconds:impactTime,speed:impactSpeed/1000},pose:time=>{
    let displacement=support-low[2];
    if (time<impactTime) {
      displacement=study.height_mm-.5*gravity*time*time;
    } else {
      const bounce=bounces.find(item=>time>=item.start && time<item.start+item.duration);
      if (bounce) {
        const elapsed=time-bounce.start;
        displacement+=bounce.speed*elapsed-.5*gravity*elapsed*elapsed;
      }
    }
    return {part:moving.id,offset:[0,0,displacement],rotation:still,reach};
  }};
}
