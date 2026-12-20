import {parseArgs} from 'node:util'
import {endpoint,baseline,observe,passed} from './verify.mjs'
let result={evidence:'not_checked',tlsBinding:'not_checked',release:'unconfirmed'}
try {
  const {values}=parseArgs({options:{url:{type:'string'},baseline:{type:'string'},json:{type:'boolean'}}})
  const host=endpoint(values.url)
  let b
  try { b=await baseline(values.baseline) } catch { throw Error('invalid_baseline') }
  result=await observe(host,b)
} catch(e){
  result.reason=e.message==='invalid_baseline'?'invalid_baseline':
    (e.message.startsWith('http_') || ['timeout','response_too_large','invalid_response','invalid_url'].includes(e.message)
      ?e.message:e.code ?? 'request_failed')
}
console.log(JSON.stringify(result,null,process.argv.includes('--json')?0:2))
process.exitCode=passed(result)?0:1
