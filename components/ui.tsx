"use client";

import { CircleAlert, LoaderCircle, X } from "lucide-react";
import Link from "next/link";
import {useEffect, useState} from "react";
import {api, defaults, type Session} from "@/lib/api";

export function Brand({compact=false}:{compact?:boolean}) {
  return <Link href="/" className="brand" aria-label="Craftors.ai home">
    <span className={compact?"brand-mark":"brand-wordmark"} aria-hidden="true"/>
  </Link>;
}
export function ErrorNote({error,onClose}:{error:string;onClose?:()=>void}) {
  return <div className="error-note" role="alert"><CircleAlert size={17}/><span>{error}</span>
    {onClose&&<button className="icon-button" aria-label="Dismiss error" onClick={onClose}><X size={16}/></button>}</div>;
}
export function Loading({label="Loading workspace"}:{label?:string}) {
  return <div className="loading" role="status"><LoaderCircle size={18} className="spin"/>{label}</div>;
}
export function useSession() {
  const [session,setSession]=useState<Session|null>(null);
  const [sessionError,setSessionError]=useState("");
  async function refreshSession() {
    try {
      const value=await api<Session>("/auth/session");
      setSession(value);
      document.documentElement.dataset.appearance=value.user?.settings.appearance||defaults.appearance;
      setSessionError("");
      return value;
    } catch (error) {
      setSessionError((error as Error).message);
      return null;
    }
  }
  useEffect(()=>{void refreshSession();},[]);
  return {session,sessionError,refreshSession};
}

