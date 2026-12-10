"use client";

// A studio light rig rendered into an environment map: two softboxes, a rim strip and a warm floor bounce.
// Metal and glossy finishes reflect it, which is what makes them read as metal and gloss. No HDR file is
// downloaded. The map is rendered for the first few frames only: the first can run before the light shapes mount,
// and re-rendering it every frame stalls software renderers.
import { Environment, Lightformer } from "@react-three/drei";
import { memo } from "react";

// Memoised: a parent re-render would hand Environment new children and restart its frame count, rebuilding the
// map on every viewer update.
export const StudioEnvironment=memo(function StudioEnvironment({intensity=1}:{intensity?:number}) {
  return <Environment resolution={256} frames={4} environmentIntensity={intensity}>
    <color attach="background" args={["#3a4246"]}/>
    <Lightformer form="rect" intensity={3.2} color="#fff6ec" position={[-4,5,3]} rotation={[-.8,-.6,0]} scale={[6,3,1]}/>
    <Lightformer form="rect" intensity={2.1} color="#eaf3ff" position={[5,3,2]} rotation={[-.4,.9,0]} scale={[4,5,1]}/>
    <Lightformer form="rect" intensity={4} color="#ffffff" position={[0,2.5,-6]} scale={[12,.6,1]}/>
    <Lightformer form="circle" intensity={1.4} color="#ffd9b0" position={[0,-5,0]} rotation={[Math.PI/2,0,0]} scale={8}/>
  </Environment>;
});
