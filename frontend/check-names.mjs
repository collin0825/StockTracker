// Before a build: names that are used and defined nowhere. The bundler takes them for something of the browser, and the page fails when somebody gets there.
import fs from 'node:fs'
import {createRequire} from 'node:module'
const babel=createRequire(createRequire(import.meta.url).resolve('@vitejs/plugin-react'))('@babel/core')
const BROWSER='window document location history navigator sessionStorage localStorage matchMedia ResizeObserver HTMLSelectElement HTMLInputElement requestAnimationFrame cancelAnimationFrame getComputedStyle indexedDB IDBKeyRange Image FileReader File createImageBitmap innerWidth innerHeight isSecureContext undefined'
const known=new Set([...Object.getOwnPropertyNames(globalThis),...BROWSER.split(' ')]),bad=[],src=new URL('src/',import.meta.url)
for(const file of fs.readdirSync(src).filter(x=>/\.jsx?$/.test(x))){
 const miss=(name,node)=>bad.push(`${file}:${node?.loc?.start.line} ${name}`)
 babel.transformSync(fs.readFileSync(new URL(file,src),'utf8'),{filename:file,configFile:false,babelrc:false,code:false,parserOpts:{plugins:['jsx']},plugins:[()=>({visitor:{
  Program:{exit(p){for(const [name,node] of Object.entries(p.scope.globals))if(!known.has(name))miss(name,node)}},
  JSXOpeningElement(p){const n=p.node.name;if(n.type==='JSXIdentifier'&&/^[A-Z]/.test(n.name)&&!p.scope.hasBinding(n.name))miss('<'+n.name+'>',n)}}})]})
}
if(bad.length){console.error('Used, but defined nowhere:\n'+bad.join('\n'));process.exit(1)}
