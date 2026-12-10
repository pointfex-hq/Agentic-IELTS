// Local staging fixture: one previously provisioned learner token per virtual user.
import http from 'k6/http';
import { check, fail, sleep } from 'k6';
const learners = JSON.parse(open(__ENV.FIXTURE));
const base = 'http://127.0.0.1:8000/api/v1';
export const options = {
  scenarios: { exams: { executor: 'per-vu-iterations', vus: 20, iterations: 1, maxDuration: '7m' } },
  thresholds: { 'http_req_failed': ['rate==0'], 'http_req_duration{name:autosave}': ['p(95)<300'] },
  summaryTrendStats: ['med','p(95)','max'],
};
export default function () {
  const learner = learners[__VU-1];
  const headers = { Authorization: 'Bearer '+learner.token, 'Content-Type':'application/json' };
  const start = http.post(base+'/attempts', JSON.stringify({test_id:learner.test_id,mode:'exam'}), {headers});
  if (!check(start, {started:r=>r.status<300})) fail('attempt start failed');
  const path=base+'/attempts/'+start.json('id');
  const section=http.post(path+'/sections/1/start',null,{headers});
  if (!check(section,{started:r=>r.status<300})) fail('section start failed');
  const until=Date.now()+300000;
  while(Date.now()<until) {
    const saved=http.put(path+'/answers',JSON.stringify({answers:[learner.answer]}),{headers,tags:{name:'autosave'}});
    check(saved,{saved:r=>r.status<300});
    sleep(5);
  }
  check(http.post(path+'/submit',null,{headers}),{submitted:r=>r.status<300});
}
