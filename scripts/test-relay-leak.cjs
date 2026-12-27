// Upstream closes a tunnel first, then the client sends last bytes and closes.
// The relay must not keep the client socket until the idle timeout.
// usage: node scripts/test-relay-leak.cjs [path/to/relay.js]   (Linux or macOS, Node 18+)
const net=require('net'),fs=require('fs'),os=require('os'),path=require('path'),{spawn,execFileSync}=require('child_process');
const sleep=ms=>new Promise(r=>setTimeout(r,ms)), BIG=8*1024*1024;
const relayJs=path.resolve(process.argv[2]||path.join(__dirname,'..','src','relay.js'));
(async()=>{
  // Fake upstream CONNECT proxy; the target hostname picks the behaviour.
  const up=net.createServer(s=>{ let b=''; s.on('error',()=>{});
    s.on('data',function h(c){ b+=c; if(!b.includes('\r\n\r\n'))return;
      s.removeListener('data',h); s.on('data',()=>{});
      const host=/CONNECT (\w+)/.exec(b)[1];
      s.write('HTTP/1.1 200 OK\r\n\r\n');
      setTimeout(()=>{ if(host==='fin')s.end('bye'); if(host==='big')s.end(Buffer.alloc(BIG,120)); if(host==='open')s.write('hi'); },100);
    });
  });
  await new Promise(r=>up.listen(0,'127.0.0.1',r));
  const upstream='http://127.0.0.1:'+up.address().port;
  // Minimal cac state: the relay refuses all traffic without a valid current env.
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'relay-state-'));
  fs.mkdirSync(dir+'/envs/test',{recursive:true});
  fs.writeFileSync(dir+'/current','test'); fs.writeFileSync(dir+'/envs/test/proxy',upstream);
  const port=await new Promise(r=>{const s=net.createServer().listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>r(p));});});
  const relay=spawn(process.execPath,[relayJs,String(port),upstream,dir+'/relay.pid'],{stdio:'ignore'});
  await sleep(1200);
  // Sockets held by the relay process: /proc on Linux, lsof elsewhere.
  const sockets=()=>{
    if(fs.existsSync('/proc/'+relay.pid+'/fd'))
      return fs.readdirSync('/proc/'+relay.pid+'/fd').filter(f=>{try{return fs.readlinkSync('/proc/'+relay.pid+'/fd/'+f).startsWith('socket:');}catch{return false;}}).length;
    let out=''; try{out=execFileSync('lsof',['-nP','-a','-p',String(relay.pid),'-iTCP'],{encoding:'utf8',stdio:['ignore','pipe','ignore']});}catch(e){out=e.stdout||'';}
    return out.split('\n').filter(l=>/TCP/.test(l)).length;
  };
  const base=sockets();
  // Opens a tunnel; on remote EOF sends last bytes, then closes.
  const tunnel=(host,slow)=>new Promise(res=>{
    const c=net.connect({port,host:'127.0.0.1',allowHalfOpen:true}); let ok=false,head='',bytes=0;
    const done=()=>{clearTimeout(t);res({ok,bytes});}, t=setTimeout(done,slow?15000:2000);
    c.on('error',()=>{}); c.on('close',done);
    c.on('connect',()=>c.write('CONNECT '+host+':443 HTTP/1.1\r\nHost: x\r\n\r\n'));
    c.on('data',d=>{ bytes+=d.length; if(!ok){head+=d; ok=head.includes('200');}
      if(host==='open'&&ok)c.end();
      if(slow){c.pause();setTimeout(()=>c.resume(),10);} });
    c.on('end',()=>setTimeout(()=>c.end('last-bytes'),50));
  });
  let ok=0; for(let i=0;i<10;i++){ ok+=(await Promise.all(Array.from({length:20},()=>tunnel('fin')))).filter(r=>r.ok).length; await sleep(300); }
  await sleep(1500);
  const stuck=sockets()-base, fresh=(await tunnel('open')).ok, big=await tunnel('big',true);
  const full=big.bytes>=BIG;
  console.log('tunnels ok: '+ok+'/200\nstuck sockets: '+stuck+'\nfresh connection: '+(fresh?'ok':'REFUSED')+'\n8 MiB to slow client: '+(full?'complete':'INCOMPLETE ('+big.bytes+' bytes)'));
  const pass=ok===200&&stuck===0&&fresh&&full; console.log(pass?'PASS':'FAIL');
  relay.kill(); fs.rmSync(dir,{recursive:true,force:true}); process.exit(pass?0:1);
})();
