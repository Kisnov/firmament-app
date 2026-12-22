// GLSL twins of layout.js + the tone-mapping chain.
import { CEL, CARTA, TARGET } from './layout.js';
const f = x => Number(x).toFixed(5);

export const starVS = `#version 300 es
precision highp float; precision highp int;
layout(location=0) in uint aFrame;
layout(location=1) in uvec4 aData;            // vmaf lo, vmaf hi, motion, detail
uniform mat4 uVP;
uniform vec2 uGal;
uniform vec3 uIt;                             // turn, span, frames
uniform uint uSeed;
uniform vec3 uStrip;                          // left, bottom, height
uniform vec2 uCarta;                          // floor, morph
uniform vec4 uLook;                           // px per world unit at w=1, exposure, fade, dim
uniform vec3 uLod;                            // brightness compensation, dpr, radius where a turn is at full light
uniform vec3 uPick;                           // selected frame, first and last frame of its scene (-1: none)
out vec3 vCol; out float vBig;
uint hash(uint n){ n=(n^(n>>16))*0x45d9f3bu; n=(n^(n>>16))*0x45d9f3bu; return n^(n>>16); }
float ease(float x){ x=clamp(x,0.,1.); return x*x*x*(x*(x*6.-15.)+10.); }
vec3 ramp(float v){                           // stellar temperature, linear light
  vec3 c=vec3(.80,.10,.07);
  c=mix(c,vec3(1.0,.20,.05),smoothstep(70.,82.,v));
  c=mix(c,vec3(1.0,.46,.13),smoothstep(82.,91.,v));
  c=mix(c,vec3(1.0,.60,.27),smoothstep(91.,95.,v));
  if(v>=95.) c=mix(vec3(.88,.93,1.0),vec3(.56,.74,1.0),smoothstep(95.,97.,v));      // the target is a line, not a fade
  return mix(c,vec3(.26,.44,1.0),smoothstep(97.,99.5,v));
}
void main(){
  float raw=float(aData.x|(aData.y<<8)); bool known=raw<65535.;
  float v=known?raw/600.:${f(TARGET)}, motion=float(aData.z)/255., detail=float(aData.w)/255.;
  float fr=float(aFrame), u=fr/uIt.z, t=uIt.x+u*uIt.y, a=t*6.283185307-1.570796327+${f(CEL.twist)}*log(${f(CEL.r0)}+t);
  uint h=hash(aFrame^uSeed); float tri=(float(h&0xffffu)+float(h>>16))/65535.-1.;
  float r=${f(CEL.r0)}+t+tri*abs(tri)*(${f(CEL.base)}+${f(CEL.spread)}*motion);
  vec3 cel=vec3(uGal.x+cos(a)*r, known?(max(v,40.)-${f(TARGET)})*${f(CEL.lift)}:0., uGal.y+sin(a)*r);
  vec3 car=vec3(uStrip.x+u*${f(CARTA.w)}, uStrip.y+(known?max(0.,(v-uCarta.x)/(100.-uCarta.x))*uStrip.z:-${f(CARTA.none)}), 0.);
  float m=ease(uCarta.y*1.5-.5*u);
  gl_Position=uVP*vec4(mix(cel,car,m),1.);
  float bad=known?smoothstep(${f(TARGET)},80.,v):0.;
  float px=uLook.x/gl_Position.w*(.05+.06*bad+.02*detail)*uLod.y;
  float size=clamp(px,1.35*uLod.y,16.*uLod.y);
  bool pick=abs(fr-uPick.x)<.5, scene=uPick.y>=0.;
  if(pick) size=max(size,9.*uLod.y);
  gl_PointSize=size;
  float e=min(1.,px/size)*uLook.y*(.55+.6*detail+2.2*bad)*uLod.x*uLook.z*uLook.w;
  // every turn holds as many frames as the next: the short inner ones would burn to white. A few stars shine more, only so they can be told apart
  float lum=float((h>>9)&1023u)/1023.; e*=mix(clamp((${f(CEL.r0)}+t)/uLod.z,.3,1.)*(.75+1.6*pow(lum,9.)),1.,m);
  if(scene) e*=fr>=uPick.y&&fr<=uPick.z?1.5:.13;
  vCol=known?ramp(v)*(pick?max(e,1.5):e):pick?vec3(1.6,1.15,.32):vec3(.2,.2,.205)*e; vBig=smoothstep(4.,12.,size);
}`;

export const starFS = `#version 300 es
precision highp float; in vec3 vCol; in float vBig; out vec4 o;
void main(){ vec2 p=gl_PointCoord*2.-1.; float d=dot(p,p); if(d>1.) discard;
  float soft=exp(-d*3.), star=exp(-d*22.)*1.6+exp(-d*4.)*.28;
  o=vec4(vCol*mix(soft,star,vBig)*(1.-d*d),1.); }`;

export const quadVS = `#version 300 es
out vec2 uv; void main(){ vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2); uv=p; gl_Position=vec4(p*2.-1.,0.,1.); }`;

export const downFS = `#version 300 es
precision highp float; in vec2 uv; uniform sampler2D t; uniform vec2 h; out vec4 o;
void main(){ vec4 s=texture(t,uv)*4.; s+=texture(t,uv-h); s+=texture(t,uv+h); s+=texture(t,uv+vec2(h.x,-h.y)); s+=texture(t,uv-vec2(h.x,-h.y)); o=s/8.; }`;

export const upFS = `#version 300 es
precision highp float; in vec2 uv; uniform sampler2D t; uniform vec2 h; out vec4 o;
void main(){ vec4 s=texture(t,uv+vec2(-h.x*2.,0.)); s+=texture(t,uv+vec2(-h.x,h.y))*2.; s+=texture(t,uv+vec2(0.,h.y*2.)); s+=texture(t,uv+h)*2.;
  s+=texture(t,uv+vec2(h.x*2.,0.)); s+=texture(t,uv+vec2(h.x,-h.y))*2.; s+=texture(t,uv+vec2(0.,-h.y*2.)); s+=texture(t,uv-h)*2.; o=s/12.; }`;

// asinh keeps the hue of dense cores (Lupton); interleaved gradient noise hides 8-bit banding
export const toneFS = `#version 300 es
precision highp float; in vec2 uv; uniform sampler2D t,b; uniform vec2 k; out vec4 o;
void main(){ vec3 c=texture(t,uv).rgb+texture(b,uv).rgb*k.x; float I=dot(c,vec3(.3,.5,.2))+1e-6;
  c*=asinh(I*k.y)/asinh(k.y*6.)/I; float mx=max(c.r,max(c.g,c.b)); if(mx>1.) c=mix(c/mx,vec3(1.),min(.32,(mx-1.)*.25));
  vec3 night=vec3(.0021,.0033,.0092); c=c*(1.-night)+night;
  c=mix(c*12.92,1.055*pow(max(c,0.),vec3(1./2.4))-.055,step(.0031308,c));
  float n=fract(52.9829189*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715)))); o=vec4(c+(n-.5)/255.,1.); }`;
