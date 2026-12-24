// Unit tests for surface measurement: node --test lib/measure.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { BoxGeometry, type BufferGeometry, CylinderGeometry, ExtrudeGeometry, Path, Shape, SphereGeometry, Vector2, Vector3 } from "three";
import { geometryOf, surfacePath } from "./measure.ts";

/** The faces of a cavity: the same triangles wound the other way, so their normals point into the hollow. */
function inward(positions:number[]):number[] {
  const out:number[]=[];
  for(let i=0;i<positions.length;i+=9)out.push(...positions.slice(i,i+3),...positions.slice(i+6,i+9),...positions.slice(i+3,i+6));
  return out;
}

function triangles(geometry:BufferGeometry, offset=new Vector3()):number[] {
  const flat=geometry.toNonIndexed().getAttribute("position");
  const out:number[]=[];
  for(let i=0;i<flat.count;i++)out.push(flat.getX(i)+offset.x,flat.getY(i)+offset.y,flat.getZ(i)+offset.z);
  return out;
}

const near=(actual:number, expected:number, tolerance:number)=>
  assert.ok(Math.abs(actual-expected)<=tolerance*expected, `${actual.toFixed(3)} is not within ${tolerance*100}% of ${expected.toFixed(3)}`);

test("on one flat face the surface distance equals the straight distance", ()=>{
  const surface=geometryOf(triangles(new BoxGeometry(40,40,40)));
  const path=surfacePath(surface,new Vector3(-15,20,-10),new Vector3(12,20,14));
  near(path.length,path.straight,.0005);
  assert.ok(path.onSurface);
});

test("over a box edge the path folds over the edge", ()=>{
  // Top-face centre to the centre of a side face: 10 mm across the top, then 10 mm down the side.
  const surface=geometryOf(triangles(new BoxGeometry(20,20,20,4,4,4)));
  const path=surfacePath(surface,new Vector3(0,10,0),new Vector3(10,0,0));
  near(path.straight,Math.SQRT2*10,.001);
  near(path.length,20,.001);
  assert.ok(path.onSurface);
  for(const p of path.points)assert.ok(Math.max(Math.abs(p.x),Math.abs(p.y),Math.abs(p.z))>=9.99, "a point left the surface");
});

test("around a box corner the path takes the shorter unfolding", ()=>{
  // From one side face to the adjacent side face at different heights: the unfolded faces give the geodesic.
  const surface=geometryOf(triangles(new BoxGeometry(20,20,20,6,6,6)));
  const a=new Vector3(10,-5,0), b=new Vector3(0,5,10);
  const path=surfacePath(surface,a,b);
  near(path.length,Math.hypot(20,10),.001);
});

test("around a cylinder the path follows the curve", ()=>{
  // A quarter turn at one height on a 10 mm radius: the arc is pi*r/2, longer than the chord r*sqrt(2).
  const surface=geometryOf(triangles(new CylinderGeometry(10,10,40,96,8)));
  const path=surfacePath(surface,new Vector3(10,0,0),new Vector3(0,0,10));
  near(path.length,Math.PI*10/2,.002);
  assert.ok(path.length>path.straight*1.1);
});

test("a path between two separate parts reports that it left the surface", ()=>{
  const surface=geometryOf([...triangles(new BoxGeometry(10,10,10)),...triangles(new BoxGeometry(10,10,10),new Vector3(30,0,0))]);
  const path=surfacePath(surface,new Vector3(5,0,0),new Vector3(25,0,0));
  assert.equal(path.onSurface,false);
});

test("on a sphere the path follows the great circle", ()=>{
  // 90 degrees of arc on a 15 mm radius: 15*pi/2, against a chord of 15*sqrt(2).
  const surface=geometryOf(triangles(new SphereGeometry(15,128,96)));
  const path=surfacePath(surface,new Vector3(15,0,0),new Vector3(0,15,0));
  near(path.length,15*Math.PI/2,.002);
});

test("on a hollow box the path stays on the outside instead of dropping onto the inner walls", ()=>{
  // A 40 mm box with 2 mm walls. Front-face centre to top-face centre: 20 mm up the front, 20 mm across the top.
  const surface=geometryOf([...triangles(new BoxGeometry(40,40,40,4,4,4)),...inward(triangles(new BoxGeometry(36,36,36,4,4,4)))]);
  const path=surfacePath(surface,new Vector3(0,0,20),new Vector3(0,20,0));
  near(path.length,40,.001);
  assert.ok(path.onSurface);
  for(const p of path.points)assert.ok(Math.max(Math.abs(p.x),Math.abs(p.y),Math.abs(p.z))>=19.99, "a point fell onto an inner wall");
});

test("between opposite faces the path goes around the part", ()=>{
  // Front centre to back centre of a 20 mm cube: 10 up, 20 over the top, 10 down (or the same around a side).
  const surface=geometryOf(triangles(new BoxGeometry(20,20,20,4,4,4)));
  const path=surfacePath(surface,new Vector3(0,0,10),new Vector3(0,0,-10));
  near(path.length,40,.001);
  assert.ok(path.onSurface);
});

test("a long path across a hollow enclosure converges to the unfolded straight line", ()=>{
  // A 200 x 50 x 80 mm box with 2.5 mm walls, from the front face to the right face. Unfolding the right face onto the
  // front plane gives the shortest path: from (-60, 30) to (100 + 25, 60) in the unfolded plane.
  const outer=new BoxGeometry(200,50,80,20,5,8), inner=new BoxGeometry(195,45,75,20,5,8);
  const surface=geometryOf([...triangles(outer,new Vector3(0,0,40)),...inward(triangles(inner,new Vector3(0,0,40)))]);
  const path=surfacePath(surface,new Vector3(-60,-25,30),new Vector3(100,0,60));
  near(path.length,Math.hypot(185,30),.001);
  assert.ok(path.onSurface);
});

test("on a plate with a hole the path goes around the hole, on CAD-style sliver triangles", ()=>{
  // A 60 mm square plate, 4 mm thick, with a 20 mm square hole. Across the hole on the top face the shortest path
  // turns at two corners of the hole: two diagonals of 10 x 10 mm and 20 mm along its edge.
  const shape=new Shape([new Vector2(-30,-30),new Vector2(30,-30),new Vector2(30,30),new Vector2(-30,30)]);
  shape.holes.push(new Path([new Vector2(-10,-10),new Vector2(-10,10),new Vector2(10,10),new Vector2(10,-10)]));
  const surface=geometryOf(triangles(new ExtrudeGeometry(shape,{depth:4,bevelEnabled:false})));
  const path=surfacePath(surface,new Vector3(-20,0,4),new Vector3(20,0,4));
  near(path.length,20+2*Math.hypot(10,10),.001);
  assert.ok(path.onSurface);
  for(const p of path.points)assert.ok(Math.abs(p.z-4)<1e-6, "the path left the top face");
});
