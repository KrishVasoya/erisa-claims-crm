import {createContext, useCallback, useContext, useEffect, useState} from 'react';
import type {ReactNode} from 'react';
import {api,setUnauthorizedHandler} from './api';
import type {Analyst} from './api';
type Auth={token:string|null;user:Analyst|null;loading:boolean;login:(email:string,password:string)=>Promise<void>;logout:()=>void};
const Context=createContext<Auth|null>(null);
export function AuthProvider({children}:{children:ReactNode}){
 const [token,setToken]=useState<string|null>(()=>sessionStorage.getItem('erisa_token'));
 const [user,setUser]=useState<Analyst|null>(null); const [loading,setLoading]=useState(!!token);
 const logout=useCallback(()=>{sessionStorage.removeItem('erisa_token');setToken(null);setUser(null)},[]);
 useEffect(()=>{setUnauthorizedHandler(logout)},[logout]);
 useEffect(()=>{let active=true;if(!token){setUser(null);setLoading(false);return} setLoading(true);api.me(token).then(u=>{if(active)setUser(u)}).catch(()=>{if(active)logout()}).finally(()=>{if(active)setLoading(false)});return()=>{active=false}},[token,logout]);
 const login=async(email:string,password:string)=>{const result=await api.login(email,password);const analyst=await api.me(result.access_token);sessionStorage.setItem('erisa_token',result.access_token);setUser(analyst);setToken(result.access_token)};
 return <Context.Provider value={{token,user,loading,login,logout}}>{children}</Context.Provider>;
}
export function useAuth(){const context=useContext(Context);if(!context)throw new Error('Auth provider missing');return context}
