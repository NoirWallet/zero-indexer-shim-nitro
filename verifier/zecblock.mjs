import {observeEndpoint} from '../.work/zecblock/server/lib/attestation-verifier.mjs'
import {endpoint, baseline, passed} from './verify.mjs'
const hostname=endpoint(process.argv[2])
const b=await baseline(process.argv[3])
const observation=await observeEndpoint({hostname,sourceUrl:b?.sourceUrl,
  baseline:b && {...b,authority:'published',referenceUrl:b.sourceUrl}})
console.log(JSON.stringify(observation,null,2))
process.exitCode=passed(observation)?0:1
