import {useSyncExternalStore} from 'react'

// Which of the two looks is shown is decided in index.html, before anything is painted; the choice stays on this device.
const KEY='theme'
export const chosenTheme=()=>{try{return localStorage.getItem(KEY)||'system'}catch{return 'system'}}
export function chooseTheme(value){try{value==='system'?localStorage.removeItem(KEY):localStorage.setItem(KEY,value)}catch{}window.applyTheme()}
const watch=fn=>{window.addEventListener('theme',fn);window.addEventListener('storage',fn);return()=>{window.removeEventListener('theme',fn);window.removeEventListener('storage',fn)}}
/** 'light' or 'dark'. Charts drawn on a canvas list it in their effect, so they are drawn again when it changes. */
export const useTheme=()=>useSyncExternalStore(watch,()=>document.documentElement.dataset.theme)
export const useChosenTheme=()=>useSyncExternalStore(watch,chosenTheme)
/** The value behind a colour name of styles.css, for a canvas that cannot use var(). */
export const tint=name=>getComputedStyle(document.documentElement).getPropertyValue(name).trim()
/** Everything the price and net worth charts have in common. */
export const chartLook=()=>({localization:{locale:'zh-TW',dateFormat:'yyyy-MM-dd'},layout:{background:{color:tint('--surface')},textColor:tint('--muted'),fontSize:12,fontFamily:getComputedStyle(document.documentElement).fontFamily},grid:{vertLines:{visible:false},horzLines:{color:tint('--border')}},rightPriceScale:{borderVisible:false},timeScale:{borderColor:tint('--border')},crosshair:{mode:0,vertLine:{color:tint('--muted'),labelBackgroundColor:tint('--cockpit-card')},horzLine:{color:tint('--muted'),labelBackgroundColor:tint('--cockpit-card')}}})
