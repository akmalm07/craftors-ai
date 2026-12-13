// Distances measured along a part's surface. Points picked on the model are joined by the shortest path over the
// tessellated surface (a discrete geodesic). The search runs over the mesh's vertices plus extra points spaced along
// every triangle edge, moving in straight lines across triangles, so every step lies on the surface by construction:
// the path goes around holes, down into recesses and never through a thin wall to its inner face. Each point is then
// slid along its edge until the path is locally shortest, which removes most of the error of the edge spacing. Between
// parts that do not touch there is no path on the surface, and the result says so.
import { BufferAttribute, BufferGeometry, type Mesh, type Object3D, Triangle, Vector3 } from "three";
import { MeshBVH } from "three-mesh-bvh";

export type SurfacePath = {points:Vector3[];length:number;straight:number;onSurface:boolean};

/** One bounding-volume hierarchy over every mesh under a part, in world coordinates. */
export function surfaceOf(root:Object3D):MeshBVH|null {
  root.updateWorldMatrix(true,true);
  const positions:number[]=[];
  const point=new Vector3();
  root.traverse(object=>{
    const mesh=object as Mesh;
    if(!mesh.isMesh)return;
    const geometry=mesh.geometry as BufferGeometry;
    const source=geometry.getAttribute("position");
    const index=geometry.getIndex();
    const count=index?index.count:source.count;
    for(let i=0;i<count;i++){
      point.fromBufferAttribute(source,index?index.getX(i):i).applyMatrix4(mesh.matrixWorld);
      positions.push(point.x,point.y,point.z);
    }
  });
  if(positions.length<9)return null;
  const merged=new BufferGeometry();
  merged.setAttribute("position",new BufferAttribute(new Float32Array(positions),3));
  return new MeshBVH(merged);
}

export function geometryOf(positions:number[]):MeshBVH {
  const geometry=new BufferGeometry();
  geometry.setAttribute("position",new BufferAttribute(new Float32Array(positions),3));
  return new MeshBVH(geometry);
}

type Hit={point:Vector3;normal:Vector3;distance:number;face:number};

export function project(surface:MeshBVH, point:Vector3):Hit {
  const hit=surface.closestPointToPoint(point,{point:new Vector3(),distance:0,faceIndex:0} as never) as unknown as
    {point:Vector3;distance:number;faceIndex:number};
  const position=surface.geometry.getAttribute("position");
  const index=surface.geometry.getIndex();
  const vertex=(k:number)=>new Vector3().fromBufferAttribute(position,index?index.getX(hit.faceIndex*3+k):hit.faceIndex*3+k);
  const normal=new Triangle(vertex(0),vertex(1),vertex(2)).getNormal(new Vector3());
  return {point:hit.point.clone(),normal,distance:hit.distance,face:hit.faceIndex};
}

const total=(points:Vector3[])=>points.reduce((sum,p,i)=>i?sum+p.distanceTo(points[i-1]):0,0);

/** The mesh as a graph: welded vertices, then extra points spaced along every edge (node ids follow that order). */
type Graph={
  positions:Float64Array;vertices:number;faces:Int32Array;faceEdges:Int32Array;edgeFaces:number[][];vertexFaces:number[][];
  edgeEnds:Int32Array;edgeFirst:Int32Array;edgeCount:Int32Array;nodeEdge:Int32Array;
};
const graphs=new WeakMap<MeshBVH,Graph>();
const NODE_BUDGET=400_000;

function graphOf(surface:MeshBVH, spacing:number):Graph {
  const cached=graphs.get(surface);
  if(cached)return cached;
  const position=surface.geometry.getAttribute("position");
  const index=surface.geometry.getIndex();
  const count=index?index.count:position.count;
  const ids=new Map<string,number>(), welded:number[]=[], faces=new Int32Array(count);
  for(let i=0;i<count;i++){
    const v=index?index.getX(i):i;
    const x=position.getX(v), y=position.getY(v), z=position.getZ(v);
    const key=`${Math.round(x*1e3)},${Math.round(y*1e3)},${Math.round(z*1e3)}`;
    let id=ids.get(key);
    if(id===undefined){id=welded.length/3;ids.set(key,id);welded.push(x,y,z);}
    faces[i]=id;
  }
  const vertices=welded.length/3;
  const edgeIds=new Map<number,number>(), ends:number[]=[], edgeFaces:number[][]=[], faceEdges=new Int32Array(count);
  const vertexFaces:number[][]=Array.from({length:vertices},()=>[]);
  for(let f=0;f<count/3;f++){
    for(let k=0;k<3;k++){
      const u=faces[f*3+k], v=faces[f*3+(k+1)%3];
      vertexFaces[u].push(f);
      const key=Math.min(u,v)*vertices+Math.max(u,v);
      let e=edgeIds.get(key);
      if(e===undefined){e=ends.length/2;edgeIds.set(key,e);ends.push(u,v);edgeFaces.push([]);}
      edgeFaces[e].push(f);faceEdges[f*3+k]=e;
    }
  }
  const at=(v:number)=>new Vector3(welded[v*3],welded[v*3+1],welded[v*3+2]);
  const lengths=Array.from({length:ends.length/2},(_,e)=>at(ends[e*2]).distanceTo(at(ends[e*2+1])));
  // Extra points every `step` mm along each edge, at most 48 per edge, with the step widened to fit the node budget.
  let step=spacing;
  const extra=(length:number)=>Math.min(48,Math.max(0,Math.ceil(length/step)-1));
  while(lengths.reduce((sum,length)=>sum+extra(length),0)+vertices>NODE_BUDGET)step*=1.5;
  const edgeFirst=new Int32Array(lengths.length), edgeCount=new Int32Array(lengths.length);
  let nodes=vertices;
  lengths.forEach((length,e)=>{edgeFirst[e]=nodes;edgeCount[e]=extra(length);nodes+=edgeCount[e];});
  const positions=new Float64Array(nodes*3), nodeEdge=new Int32Array(nodes).fill(-1);
  positions.set(welded);
  lengths.forEach((_,e)=>{
    const a=at(ends[e*2]), b=at(ends[e*2+1]), n=edgeCount[e];
    for(let j=0;j<n;j++){
      const p=a.clone().lerp(b,(j+1)/(n+1)), id=edgeFirst[e]+j;
      positions[id*3]=p.x;positions[id*3+1]=p.y;positions[id*3+2]=p.z;nodeEdge[id]=e;
    }
  });
  const graph={positions,vertices,faces,faceEdges,edgeFaces,vertexFaces,edgeEnds:Int32Array.from(ends),edgeFirst,edgeCount,nodeEdge};
  graphs.set(surface,graph);
  return graph;
}

/** Shortest path over the mesh from a to b as graph nodes, or null when they are on parts that do not touch. */
function route(graph:Graph, surface:MeshBVH, a:Vector3, b:Vector3):number[]|null {
  const {positions,vertices,faces,faceEdges,edgeFaces,vertexFaces,edgeFirst,edgeCount,nodeEdge}=graph;
  const nodes=positions.length/3, goal=nodes;
  const faceNodes=(f:number, visit:(n:number)=>void)=>{
    for(let k=0;k<3;k++){
      visit(faces[f*3+k]);
      const e=faceEdges[f*3+k];
      for(let j=0;j<edgeCount[e];j++)visit(edgeFirst[e]+j);
    }
  };
  const gap=(n:number, p:Vector3)=>Math.hypot(positions[n*3]-p.x,positions[n*3+1]-p.y,positions[n*3+2]-p.z);
  const between=(n:number, m:number)=>Math.hypot(positions[n*3]-positions[m*3],positions[n*3+1]-positions[m*3+1],positions[n*3+2]-positions[m*3+2]);
  const fa=project(surface,a).face, fb=project(surface,b).face;
  if(fa===fb)return [];
  const cost=new Float64Array(nodes+1).fill(Infinity), previous=new Int32Array(nodes+1).fill(-1);
  const done=new Uint8Array(nodes+1), last=new Uint8Array(nodes);
  faceNodes(fb,n=>{last[n]=1;});
  const heap:number[]=[], keys:number[]=[];
  const push=(key:number, n:number)=>{
    heap.push(n);keys.push(key);let i=heap.length-1;
    while(i>0){
      const up=(i-1)>>1;if(keys[up]<=keys[i])break;
      [heap[up],heap[i]]=[heap[i],heap[up]];[keys[up],keys[i]]=[keys[i],keys[up]];i=up;
    }
  };
  const pop=()=>{
    const top=heap[0], n=heap.pop()!, key=keys.pop()!;
    if(heap.length){
      heap[0]=n;keys[0]=key;let i=0;
      for(;;){
        const l=i*2+1, r=l+1;let m=i;
        if(l<heap.length&&keys[l]<keys[m])m=l;
        if(r<heap.length&&keys[r]<keys[m])m=r;
        if(m===i)break;
        [heap[m],heap[i]]=[heap[i],heap[m]];[keys[m],keys[i]]=[keys[i],keys[m]];i=m;
      }
    }
    return top;
  };
  faceNodes(fa,n=>{const d=gap(n,a);if(d<cost[n]){cost[n]=d;previous[n]=-2;push(d+gap(n,b),n);}});
  while(heap.length){
    const n=pop();
    if(n===goal)break;
    if(done[n])continue;
    done[n]=1;
    if(last[n]){const d=cost[n]+gap(n,b);if(d<cost[goal]){cost[goal]=d;previous[goal]=n;push(d,goal);}}
    const around=n<vertices?vertexFaces[n]:edgeFaces[nodeEdge[n]];
    for(const f of around)faceNodes(f,m=>{
      if(done[m]||m===n)return;
      const d=cost[n]+between(n,m);
      if(d<cost[m]){cost[m]=d;previous[m]=n;push(d+gap(m,b),m);}
    });
  }
  if(previous[goal]<0)return null;
  const path:number[]=[];
  for(let n=previous[goal];n>=0;n=previous[n])path.push(n);
  return path.reverse();
}

/** Shortest path on the surface between two points that lie on it (millimetres in, millimetres out). */
export function surfacePath(surface:MeshBVH, a:Vector3, b:Vector3, {spacing=1, sweeps=80}={}):SurfacePath {
  const straight=a.distanceTo(b);
  const graph=graphOf(surface,spacing);
  const nodes=route(graph,surface,a,b);
  if(!nodes)return {points:[a.clone(),b.clone()],length:straight,straight,onSurface:false};
  const {positions,nodeEdge,edgeEnds}=graph;
  const node=(n:number)=>new Vector3(positions[n*3],positions[n*3+1],positions[n*3+2]);
  const points=[a.clone(),...nodes.map(node),b.clone()];
  // Slide each point that lies on an edge along that edge to where the path through it is shortest. A point stays on
  // its edge, and the edge belongs to the faces on both sides of it, so the path never leaves the surface.
  const sliders=nodes.map((n,i)=>({i:i+1,edge:nodeEdge[n]})).filter(slider=>slider.edge>=0)
    .map(({i,edge})=>({i,from:node(edgeEnds[edge*2]),to:node(edgeEnds[edge*2+1])}));
  const at=new Vector3();
  for(let sweep=0;sweep<sweeps;sweep++){
    let moved=0;
    for(const {i,from,to} of sliders){
      const before=points[i-1], after=points[i+1];
      const length=(t:number)=>at.copy(from).lerp(to,t).distanceTo(before)+at.distanceTo(after);
      let low=0, high=1;
      for(let k=0;k<40;k++){
        const m1=low+(high-low)/3, m2=high-(high-low)/3;
        if(length(m1)<length(m2))high=m2;else low=m1;
      }
      const next=from.clone().lerp(to,(low+high)/2);
      moved=Math.max(moved,next.distanceTo(points[i]));
      points[i]=next;
    }
    if(moved<1e-5)break;
  }
  return {points,length:total(points),straight,onSurface:true};
}

/** Points lifted slightly off the surface so the drawn path is not hidden by the faces it lies on. */
export function lifted(surface:MeshBVH, points:Vector3[], height=0.2):Vector3[] {
  return points.map(p=>{
    const hit=project(surface,p);
    return hit.point.clone().addScaledVector(hit.normal,height);
  });
}
