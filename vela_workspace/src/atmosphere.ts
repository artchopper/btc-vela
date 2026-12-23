const motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');

function installDepthField(): void {
  const canvas = document.createElement('canvas');
  canvas.className = 'vela-depth-field';
  canvas.setAttribute('aria-hidden', 'true');
  Object.assign(canvas.style, { position:'fixed', inset:'0', width:'100%', height:'100%', zIndex:'0', pointerEvents:'none', opacity:'1' });
  document.body.prepend(canvas);
  const gl = canvas.getContext('webgl', { alpha:true, antialias:false, depth:false, stencil:false, powerPreference:'low-power' });
  if (!gl) { canvas.remove(); return; }

  const vertexSource = 'attribute vec2 position; varying vec2 vUv; void main(){ vUv=position*.5+.5; gl_Position=vec4(position,0.,1.); }';
  const fragmentSource = [
    'precision mediump float; varying vec2 vUv; uniform vec2 resolution; uniform float time; uniform float motion;',
    'float hash(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}',
    'float noise(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(hash(i),hash(i+vec2(1.,0.)),f.x),mix(hash(i+vec2(0.,1.)),hash(i+vec2(1.,1.)),f.x),f.y);}',
    'void main(){vec2 uv=vUv;float t=time*motion;vec3 col=vec3(.012,.022,.036);',
    'float glow=exp(-length((uv-vec2(.72,.46))*vec2(1.,1.25))*3.);col+=vec3(.025,.105,.23)*glow;',
    'float horizon=.39+.025*sin(t*.22);float depth=max(.025,1.-uv.y);float perspective=1./(depth*2.35+.08);',
    'float wave=sin(uv.x*10.+t*.55+uv.y*7.)*.018+sin(uv.x*19.-t*.32+uv.y*13.)*.008;',
    'float gx=abs(fract((uv.x-.5)*18.*perspective)-.5);float gy=abs(fract((uv.y-horizon+wave)*25.*perspective)-.5);',
    'float lx=1.-smoothstep(.012,.035,gx);float ly=1.-smoothstep(.012,.035,gy);float fade=smoothstep(.30,.92,uv.y);',
    'col+=vec3(.035,.19,.38)*(lx+ly*.72)*fade*.72;',
    'float ribbon=0.;for(int i=0;i<4;i++){float fi=float(i);float yy=.48+fi*.095+sin(uv.x*5.+t*.42+fi*1.7)*.035+sin(uv.x*11.-t*.23+fi)*.012;ribbon+=exp(-abs(uv.y-yy)*(75.+fi*8.))*(.42-fi*.065);}',
    'col+=vec3(.045,.28,.58)*ribbon;float sweep=exp(-pow((uv.y-(.58+.12*sin(t*.35+uv.x*3.)))*18.,2.));col+=vec3(.025,.12,.26)*sweep*.55;',
    'vec2 cell=floor(uv*vec2(95.,58.));float rnd=hash(cell);float twinkle=step(.994,rnd)*(.35+.65*sin(t*1.8+rnd*30.));col+=vec3(.24,.48,.78)*twinkle*.45;',
    'float grain=noise(uv*vec2(310.,190.)+t*.05);col+=vec3(.012,.02,.035)*(grain-.5);',
    'float leftFade=smoothstep(.02,.48,uv.x);col*=mix(.22,1.,leftFade);float vignette=1.-.32*length((uv-.5)*vec2(.9,1.));col*=vignette;gl_FragColor=vec4(col,1.);}'
  ].join('\n');

  const compile=(type:number,source:string):WebGLShader|null=>{const s=gl.createShader(type);if(!s)return null;gl.shaderSource(s,source);gl.compileShader(s);if(!gl.getShaderParameter(s,gl.COMPILE_STATUS)){gl.deleteShader(s);return null;}return s;};
  const vs=compile(gl.VERTEX_SHADER,vertexSource),fs=compile(gl.FRAGMENT_SHADER,fragmentSource);
  if(!vs||!fs){canvas.remove();return;}
  const program=gl.createProgram();if(!program){canvas.remove();return;}
  gl.attachShader(program,vs);gl.attachShader(program,fs);gl.linkProgram(program);
  if(!gl.getProgramParameter(program,gl.LINK_STATUS)){canvas.remove();return;}
  gl.useProgram(program);
  const buffer=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,buffer);
  gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([-1,-1,1,-1,-1,1,1,1]),gl.STATIC_DRAW);
  const pos=gl.getAttribLocation(program,'position');gl.enableVertexAttribArray(pos);gl.vertexAttribPointer(pos,2,gl.FLOAT,false,0,0);
  const resolution=gl.getUniformLocation(program,'resolution'),time=gl.getUniformLocation(program,'time'),motion=gl.getUniformLocation(program,'motion');
  let raf=0,last=0,visible=!document.hidden,start=performance.now();
  const render=(stamp:number):void=>{if(!visible)return;if(stamp-last<33&&!motionQuery.matches){raf=requestAnimationFrame(render);return;}last=stamp;gl.uniform1f(time,(stamp-start)/1000);gl.uniform1f(motion,motionQuery.matches?0:1);gl.drawArrays(gl.TRIANGLE_STRIP,0,4);if(!motionQuery.matches)raf=requestAnimationFrame(render);};
  const resize=():void=>{const dpr=Math.min(window.devicePixelRatio||1,1.35),w=Math.max(1,Math.floor(innerWidth*dpr)),h=Math.max(1,Math.floor(innerHeight*dpr));canvas.width=w;canvas.height=h;gl.viewport(0,0,w,h);gl.uniform2f(resolution,w,h);render(performance.now());};
  document.addEventListener('visibilitychange',()=>{visible=!document.hidden;cancelAnimationFrame(raf);if(visible){last=0;raf=requestAnimationFrame(render);}});
  motionQuery.addEventListener('change',()=>{cancelAnimationFrame(raf);last=0;if(visible)raf=requestAnimationFrame(render);});
  window.addEventListener('resize',resize,{passive:true});resize();if(!motionQuery.matches)raf=requestAnimationFrame(render);
}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',installDepthField,{once:true});else installDepthField();


// Premium 3D BTC coin layer — decorative only; no trading logic or data hooks.
function installVelaCoin3D(): void {
  if (document.querySelector('.vela-coin-scene')) return;
  const scene = document.createElement('div');
  scene.className = 'vela-coin-scene';
  scene.setAttribute('aria-hidden', 'true');
  scene.innerHTML = '<div class="vela-coin-orbit vela-coin-orbit--one"></div><div class="vela-coin-orbit vela-coin-orbit--two"></div><div class="vela-coin"><div class="vela-coin-edge"></div><div class="vela-coin-face vela-coin-face--back"><span>₿</span></div><div class="vela-coin-face vela-coin-face--front"><span class="vela-coin-mark">₿</span><i class="vela-coin-rim"></i><small>BITCOIN · DECENTRALIZED · 2009</small></div></div><div class="vela-coin-halo"></div>';
  document.body.append(scene);
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)');
  if (!reduce.matches) {
    let frame = 0;
    window.addEventListener('pointermove', event => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const x = (event.clientX / Math.max(1, innerWidth) - .5) * 7;
        const y = (event.clientY / Math.max(1, innerHeight) - .5) * 5;
        scene.style.setProperty('--coin-shift-x', x.toFixed(2) + 'px');
        scene.style.setProperty('--coin-shift-y', y.toFixed(2) + 'px');
      });
    }, { passive: true });
  }
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', installVelaCoin3D, { once: true });
else installVelaCoin3D();
