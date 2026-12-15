const models = {};
function unpack(s) {
  const b=atob(s), bytes=new Uint8Array(b.length);
  for(let i=0;i<b.length;i++)bytes[i]=b.charCodeAt(i);
  return bytes.buffer;
}
async function initialize(){
  let wasm=false;
  try {
    tf.env().set('WASM_HAS_MULTITHREAD_SUPPORT',false);
    tf.wasm.setWasmPaths('embedded/',true);
    tf.env().platform.fetch=async (url)=>{
      const name=url.split('/').pop();
      if(!binary[name])throw Error('Missing local backend');
      return new Response(unpack(binary[name]));
    };
    wasm=await Promise.race([tf.setBackend('wasm'),new Promise(resolve=>setTimeout(()=>resolve(false),5000))]);
  }catch{}
  if(!wasm)await tf.setBackend('cpu');
  await tf.ready();
  for(const name of Object.keys(packs)){
    const [json,weights]=packs[name];
    const {weightsManifest,...def}=json;
    models[name]=await tf.loadGraphModel(tf.io.fromMemory({...def,weightSpecs:weightsManifest[0].weights,weightData:unpack(weights)}));
    delete packs[name];
  }
}
function infer(name,src){
  const n=src.width;
  const pixels=src.getContext("2d").getImageData(0,0,n,n).data;
  const raw=name==='movenet-lightning', blaze=name==='blazeface';
  const rgb=raw?new Int32Array(n*n*3):new Float32Array(n*n*3);
  for(let i=0,j=0;i<pixels.length;i++)if(i%4!==3)
    rgb[j++]=raw?pixels[i]:blaze?pixels[i]/127.5-1:pixels[i]/255;
  return tf.tidy(()=>{
    const input=tf.tensor4d(rgb,[1,n,n,3],raw?'int32':'float32');
    const tensors=[models[name].execute(input)].flat();
    return Object.fromEntries(tensors.map(x=>[x.size,x.dataSync().slice()]));
  })
}
function crop(img,n,cx,cy,extent,flip=false){
  const c=new OffscreenCanvas(n,n),ctx=c.getContext('2d',{willReadFrequently:true});
  ctx.imageSmoothingQuality='high';
  if(flip){ctx.translate(n,0);ctx.scale(-1,1)}
  ctx.fillStyle='black';ctx.fillRect(0,0,n,n);
  ctx.drawImage(img,cx-extent/2,cy-extent/2,extent,extent,0,0,n,n);
  return c;
}
function locate(img){
  const w=img.width,h=img.height,extent=Math.max(w,h);
  const detected=infer('blazeface',crop(img,256,w/2,h/2,extent)),found=[];
  for(const n of [512,384]){
    const scores=detected[n],boxes=detected[n*16],stride=n===512?16:32;
    for(let i=0;i<n;i++){
      const conf=1/(1+Math.exp(-scores[i]));
      if(conf<.65)continue;
      const a=Math.floor(i/(n===512?2:6)),k=i*16,cols=256/stride;
      const x=w/2+((a%cols+.5)*stride+boxes[k]-128)*extent/256;
      const y=h/2+((Math.floor(a/cols)+.5)*stride+boxes[k+1]-128)*extent/256;
      const size=Math.max(boxes[k+2],boxes[k+3])*extent/256;
      if(x>0&&x<w&&y>0&&y<h&&size>=18)found.push({x,y,size,conf});
    }
  }
  const faces=[];
  for(const f of found.sort((a,b)=>b.conf-a.conf)){
    if(faces.every(other=>Math.hypot(f.x-other.x,f.y-other.y)>.56*Math.max(other.size,f.size)))faces.push(f);
  }
  return faces.sort((a,b)=>b.size*b.conf-a.size*a.conf);
}
function faceInfo(img,box){
  const face=crop(img,192,box.x,box.y,box.size*2.35);
  const result=infer('facemesh',face);
  if(result[1][0]<.8)return null;
  const points=result[1404];
  const xy=i=>[points[3*i],points[3*i+1]];
  const span=(i,j)=>Math.hypot(xy(i)[0]-xy(j)[0],xy(i)[1]-xy(j)[1]);
  const width=span(234,454),height=span(10,152);
  if(height<45||width<25)return null;
  const yaw=(xy(1)[0]-(xy(234)[0]+xy(454)[0])/2)/width;
  const tilt=Math.atan2(xy(263)[1]-xy(33)[1],xy(263)[0]-xy(33)[0]);
  const eyes=[];
  for(const [a,b,u,d,flip] of [[33,133,159,145,false],[362,263,386,374,true]]){
    const len=span(a,b),open=span(u,d)/len;
    if(len<10||open<.16||len*box.size*2.35/192<11||Math.abs(yaw)>.32)continue;
    const eye=crop(face,64,(xy(a)[0]+xy(b)[0])/2,(xy(a)[1]+xy(b)[1])/2,len*2.3,flip);
    const out=infer('iris',eye)[228];
    const ax=out[0],ay=out[1],bx=out[24],by=out[25];
    const dx=bx-ax,dy=by-ay,den=dx*dx+dy*dy;
    const fx=((out[213]-ax)*dx+(out[214]-ay)*dy)/den;
    if(den>180&&fx>.12&&fx<.88)eyes.push((flip?-1:1)*(fx-.5));
  }
  return {yaw,tilt,eyes,scale:height/192*box.size*2.35/img.height};
}
function analyze(data){
  const img=new OffscreenCanvas(data.width,data.height);
  img.getContext('2d',{willReadFrequently:true}).putImageData(data,0,0);
  const w=img.width,h=img.height,extent=Math.max(w,h);
  const faces=locate(img),face=faces.length?faceInfo(img,faces[0]):null;
  const pose=infer('movenet-lightning',crop(img,192,w/2,h/2,extent))[51];
  const pts=Array.from({length:17},(_,i)=>[.5+(pose[i*3+1]-.5)*extent/w,.5+(pose[i*3]-.5)*extent/h,pose[i*3+2]]);
  return {faces:faces.map(b=>[b.x/w,b.y/h,b.size/h,b.conf]),face,pts,backend:tf.getBackend(),tensors:tf.memory().numTensors};
}
let init;
self.onmessage=async({data})=>{
 try{await (init??=initialize());self.postMessage(analyze(data))}
 catch(err){self.postMessage({failure:String(err),trace:err.stack?.slice(0,500)})}
};
