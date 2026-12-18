"""Render an offline copy with a throwaway profile. All fetches are mocks."""

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHROME = (
    shutil.which("google-chrome")
    or shutil.which("chromium")
    or str(
        Path(os.environ.get("PROGRAMFILES", "C:/Program Files")) / "Google/Chrome/Application/chrome.exe"
    )
)


@unittest.skipUnless(Path(CHROME).is_file(), "Chrome not installed")
class Frontend(unittest.TestCase):
    def test_offline_page(self):
        html = (ROOT / "automationsystem/index.html").read_text(encoding="utf8")
        html = re.sub(r"const (\w+API_KEY)\s*=.*?;", r"const \1='';", html)
        html = html.replace(
            "<head>",
            """<head><meta http-equiv="Content-Security-Policy" content="connect-src 'none'; img-src 'none'; font-src 'none'">
          <script>
          window.failures=[];
          window.onerror=(msg,url,line)=>failures.push('line '+line+' '+msg);
          window.onunhandledrejection=e=>failures.push(e.reason.message);
          const legacy={id:'legacy',fullName:'One Example',phone:'(202) 555-0142',address:'Main St 75001'};
          localStorage.setItem('serviceHistory',JSON.stringify([legacy]));
          const requests=[];
          let reply;
          window.fetch=async(url,opts)=>{
            if(opts?.body) requests.push(JSON.parse(opts.body));
            const result=url.endsWith('/run')?await new Promise(r=>reply=r):url.includes('/jobs')?{jobs:[],cursor:1}:{};
            return {ok:true,json:async()=>result};
          };
          window.confirm=()=>false;
          window.open=(url,target,flags)=>window.opened=[url,target,flags];
          </script>""",
        )
        html = html.replace(
            "window.getTechForSelenium = getTechForSelenium;",
            """
          window.v2={historyMatch,orderUrl,renderHistoryList,historyUpdate,receiveJob,restoreItemToForm,
                     dispatchAppointment,getEntryPayload,loadHistory,validateEntry,saveNote,ui,byId,selectJob,syncZipFromAddress};
        """,
        )
        html = html.replace(
            "</body>",
            """<output id="outcome">NO RESULT</output><script>
        setTimeout(async()=>{
          function check(ok,label){ if(!ok) failures.push(label); }
          try {
            const {ui,byId,historyMatch,orderUrl,historyUpdate,receiveJob,restoreItemToForm,renderHistoryList}=v2;
            const p={appointment_id:'appt-1',id:'appt-1',firstName:'Jane',lastName:'Demo',fullName:'Jane Demo',
              startTime:'1:00 PM',endTime:'4:00 PM',tech:'Emin',deviceProblem:'LG fridge leaking',
              day:'12/18/2099',phone:'(202) 555-0198',address:'1 Demo Road TX 75001',sc:'99',email:'demo@example.com',
              note:'front door',status:'Completed',summary:'<img onerror=alert(1)>'};
            const row={...p,verified:true,ord:'ORD-4821'};
            const job={p,id:'job',job_id:'job',op:'run',state:'RUNNING',steps:[],checks:{},stage:2,
              created:1,updated:2,manual:0,retries:0,elapsed:0,step:'Connect',slack:'pending'};
            check(historyMatch(legacy,'example 202555 75001'),'legacy multi search');
            for(const q of ['ord4821','ORD-4821','4821','jane 5550198 lg','(202) 555-0198','front completed','emin demo@'])
              check(historyMatch(row,q),'search '+q);
            check(!orderUrl(legacy) && !orderUrl({...row,ord:'../ORD-1'}),'invalid order');
            check(orderUrl(row)==='https://saas.solutionappliancesrepair.com/orders/ORD-4821','url');
            const arr=[legacy];
            historyUpdate(arr,job,new Set());
            historyUpdate(arr,{...job,updated:3,ord:row.ord,checks:{crm:{value:row.ord}}},new Set());
            check(arr.length===2 && arr[0]===legacy && arr[1].verified,'upsert');
            receiveJob(job);
            check(byId('monitorTitle').textContent.includes('Jane Demo'),'refresh progress');
            check(byId('monitor').closest('header') && !byId('monitor').open,'compact header');
            check(byId('quickAction').textContent==='Stop','stop active job');
            renderHistoryList([legacy,row,{...row,id:'two',appointment_id:'two',ord:'ORD-123'}]);
            const rows=ui.historyList.children;
            check(rows[0].querySelector('.order-split') && !rows[1].querySelector('img'),'legacy and escaped');
            const buttons=rows[1].querySelectorAll('.order-split button');
            check(buttons.length===4,'split targets');
            buttons[0].click();
            check(opened[0]===orderUrl(row) && opened[1]==='_blank' && opened[2].includes('noopener'),'view');
            buttons[1].click();
            const menu=rows[1].querySelector('.order-split span');
            check(!menu.hidden,'menu opens');
            document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}));
            check(menu.hidden,'escape closes');
            buttons[1].click();document.body.click();check(menu.hidden,'outside closes');
            for(const i of [2,3]){
              buttons[1].click(); buttons[i].click();
              check(byId('orderInput').value==='ORD-4821' && byId('orderInput').readOnly,'correct target');
              check(byId('orderAction').value===(i===2?'reschedule':'cancel'),'correct action');
              byId('closeOrderDialog').click();
            }
            check(!ui.firstName.value && !requests.length,'row isolation');
            restoreItemToForm({...p,id:'new',appointment_id:'new',startTime:'2:00 PM'});
            await v2.saveNote();
            await v2.saveNote();
            check(JSON.parse(localStorage.serviceHistory).length===3,'SAVE upsert and returning customer');
            const snapshot=v2.getEntryPayload();
            check(snapshot.day===p.day && !v2.validateEntry(snapshot),'valid date restore');
            const run=v2.dispatchAppointment('/run');
            check(requests.length===1 && ui.firstName.value==='Jane','wait for persistence');
            await v2.dispatchAppointment('/run');
            check(requests.length===1,'double click');
            ui.firstName.value='Edited';
            reply({...job,p:snapshot,id:'newjob',job_id:'newjob'});
            await run;
            check(ui.firstName.value==='Edited' && requests[0].firstName==='Jane','immutable input');
            check(JSON.parse(localStorage.serviceHistory)[0].id==='legacy','retained history');
            check(v2.getEntryPayload().appointment_id!==snapshot.appointment_id,'edits get new identity');
            const change={...job,op:'reschedule',p:{...p,ord:row.ord,day:'12/21/2099'},updated:4};
            historyUpdate(arr,change,new Set());check(arr[1].day===p.day,'schedule unchanged before confirmation');
            historyUpdate(arr,{...change,state:'COMPLETED',updated:5,checks:{reschedule:{value:row.ord}}},new Set());
            check(arr[1].day==='12/21/2099','verified schedule applied');
            const picker=byId('availTechSelect');
            for (const zip of ['40202','40258','40031','40165']) {
              v2.syncZipFromAddress('12345 Sample St, KY '+zip+'-1234');
              check(picker.disabled && picker.value==='Edem Sary','availability tech '+zip);
              check(ui.techSelect.disabled && ui.techSelect.value==='Edem','appointment tech '+zip);
            }
            v2.syncZipFromAddress('40202 Sample St, TX 75001');
            check(!picker.disabled && !ui.techSelect.disabled,'release Louisville lock');
          } catch(e){failures.push(e.message+' '+e.stack?.split('\\n')[1]);}
          document.getElementById('outcome').textContent=failures.length?failures.join(' | '):'PASS';
        },100);
        </script></body>""",
        )
        with tempfile.TemporaryDirectory() as d:
            page = Path(d) / "offline.html"
            page.write_text(html, encoding="utf8")
            result = subprocess.run(
                [
                    CHROME,
                    "--headless=new",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-background-networking",
                    "--disable-sync",
                    "--disable-extensions",
                    "--host-resolver-rules=MAP * ~NOTFOUND",
                    "--user-data-dir=" + str(Path(d) / "profile"),
                    "--virtual-time-budget=900",
                    "--dump-dom",
                    page.as_uri(),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=25,
            )
            report = re.search(
                r'<output id="outcome">(.*?)</output>', result.stdout.decode("utf8", "replace"), re.S
            )
            if not report:
                self.fail("Isolated renderer unavailable, exit " + str(result.returncode))
            self.assertEqual(report[1], "PASS")
