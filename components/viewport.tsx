"use client";

import dynamic from "next/dynamic";
import { Loading } from "./ui";

const Viewport = dynamic(()=>import("./scene"),{ssr:false,loading:()=><Loading label="Opening 3D viewport"/>});
export default Viewport;

