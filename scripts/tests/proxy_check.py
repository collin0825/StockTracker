"""What the two web servers pass on to the API, seen from the API's side (run by scripts/test-proxy.sh).

This program is the API: it answers with the headers it received. It then calls itself through both servers with
headers a visitor could have written."""
import http.client
import json
import threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

state={'login':'off'}   # what the real API says at /auth/tailscale/enabled; a number: it fails like that
FORGED={'Tailscale-User-Login':'boss@example.com','Tailscale-User-Name':'Boss','Tailscale-User-Profile-Pic':'https://example.com/x.png','Tailscale-App-Capabilities':'{}','Tailscale-Headers-Info':'x',
        'Tailscale_User_Login':'boss@example.com','X-Real-IP':'100.64.0.9','X-Forwarded-For':'100.64.0.9','Cookie':'wos_session=sess_x','Authorization':'Bearer x','X-API-Key':'wos_key'}


class Api(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'

    def answer(self):
        body=self.rfile.read(int(self.headers.get('content-length') or 0));said=json.dumps({'path':self.path,'method':self.command,'body':body.decode(),'headers':{k.lower():v for k,v in self.headers.items()}}).encode();code=200
        if self.path=='/api/v1/auth/tailscale/enabled':state['asked']=dict(self.headers);code,said=(state['login'],b'broken') if isinstance(state['login'],int) else (204,b'')
        self.send_response(code)
        if code==204:self.send_header('X-Tailscale-Login',state['login'])
        self.send_header('Content-Length',str(len(said)));self.end_headers();self.wfile.write(said)

    do_GET=do_POST=answer
    def log_message(self,*_):pass


def ask(host,path,method='GET',body=None,**headers):
    c=http.client.HTTPConnection(host,timeout=3);c.request(method,path,body,{**FORGED,**headers});r=c.getresponse();text=r.read().decode()
    return r.status,json.loads(text) if text.startswith('{') else {}


def tailscale(found):return {k:v for k,v in found['headers'].items() if k.startswith('tailscale')}


def main():
    server=ThreadingHTTPServer(('0.0.0.0',8000),Api);server.handle_error=lambda *_:None;threading.Thread(target=server.serve_forever,daemon=True).start();checks=0
    def check(ok,what):
        nonlocal checks
        if not ok:raise SystemExit('FAILED: '+str(what))
        checks+=1
    for path in ('/api/v1/auth/status','/api/v1/auth/tailscale','/api/v1/ledger/accounts'):
        code,seen=ask('web:8080',path);check(code==200 and tailscale(seen)=={},('off',path,seen))
    state['login']='on'
    code,seen=ask('web:8080','/api/v1/auth/status');check(tailscale(seen)=={'tailscale-user-login':'boss@example.com','tailscale-user-name':'Boss'},('on',seen))
    check(not {k.lower() for k in state['asked']}&{'cookie','authorization','x-forwarded-for','tailscale-user-login'},('the question itself carries nothing',state['asked']))
    h=seen['headers'];check(h['x-real-ip']!='100.64.0.9' and h['x-forwarded-for']=='100.64.0.9, '+h['x-real-ip'],('addresses',h));check(h['cookie']=='wos_session=sess_x' and h['authorization']=='Bearer x',('session',h))
    code,seen=ask('web:8080','/api/v1/auth/tailscale','POST','{"remember":true}',**{'Content-Type':'application/json'});check((seen['method'],seen['body'],seen['headers']['content-type'])==('POST','{"remember":true}','application/json') and len(tailscale(seen))==2,('body',seen))
    check(tailscale(ask('web:8080','/api/v1/auth/status',**{'Tailscale-Funnel-Request':'?1'})[1])['tailscale-funnel-request']=='?1','a visitor from the internet is still marked as one')
    for path in ('/api/v1/ledger/accounts','/api/v1/webhooks/apple-pay','/api/v1/authority'):check(tailscale(ask('web:8080',path)[1])=={},('elsewhere',path))
    check(ask('web:8080','/api/v1/quotes',**{'Upgrade':'websocket','Connection':'Upgrade'})[1]['headers']['connection']=='upgrade','live quotes')
    for broken in (401,404,500,503):
        state['login']=broken;code,seen=ask('web:8080','/api/v1/auth/login','POST','{}');check(code==200 and tailscale(seen)=={} and seen['body']=='{}',('no answer about the setting',broken,code,seen))
    state['login']='on';state.pop('asked');check(ask('web:8080','/_tailscale_login')[0] in (204,404) and 'asked' not in state,'the question cannot be asked from outside')
    # The other server faces the internet and only takes payments in.
    code,seen=ask('gateway:8081','/api/v1/webhooks/apple-pay','POST','{"amount":1}');h=seen['headers']
    check(code==200 and tailscale(seen)=={} and not {'cookie','authorization'}&set(h) and h['x-api-key']=='wos_key' and seen['body']=='{"amount":1}',('gateway',seen));check('100.64.0.9' not in (h['x-real-ip'],h['x-forwarded-for']),('gateway addresses',h))
    for path in ('/api/v1/auth/status','/api/v1/auth/tailscale','/'):check(ask('gateway:8081',path)[0]==403,('gateway',path))
    print(f'{checks} proxy checks passed')


main()
