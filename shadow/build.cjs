const path=require('node:path')
const {build}=require('esbuild')
build({
 absWorkingDir:path.resolve(__dirname,'..'),
 bundle:true,minify:true,entryPoints:['environment.js'],
 outfile:process.argv[2]||'public/environment.bundle.js',
 define:{'import.meta.url':'location.href'}
}).catch(error=>{console.error(error);process.exitCode=1})
