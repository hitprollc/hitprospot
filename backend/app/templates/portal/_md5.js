function hpsMd5(s){function a(x,y){var l=(x&0xFFFF)+(y&0xFFFF);return(((x>>16)+(y>>16)+(l>>16))<<16)|(l&0xFFFF)}
function r(n,c){return(n<<c)|(n>>>(32-c))}
var i,n=s.length,x=[];for(i=0;i<n*8;i+=8)x[i>>5]|=(s.charCodeAt(i/8)&0xFF)<<(i%32);
x[n*8>>5]|=0x80<<((n*8)%32);x[(((n*8)+64)>>>9<<4)+14]=n*8;
var A=1732584193,B=-271733879,C=-1732584194,D=271733878,S=[7,12,17,22,5,9,14,20,4,11,16,23,6,10,15,21],
T=[];for(i=0;i<64;i++)T[i]=Math.floor(Math.abs(Math.sin(i+1))*4294967296)|0;
for(i=0;i<x.length;i+=16){var oa=A,ob=B,oc=C,od=D,j,f,g,tmp;for(j=0;j<64;j++){
if(j<16){f=(B&C)|(~B&D);g=j}else if(j<32){f=(B&D)|(C&~D);g=(5*j+1)%16}else if(j<48){f=B^C^D;g=(3*j+5)%16}else{f=C^(B|~D);g=(7*j)%16}
tmp=D;D=C;C=B;B=a(B,r(a(a(A,f),a(T[j],x[i+g]|0)),S[(j>>4)*4+(j%4)]));A=tmp}
A=a(A,oa);B=a(B,ob);C=a(C,oc);D=a(D,od)}
var h="",w=[A,B,C,D];for(i=0;i<16;i++)h+=((w[i>>2]>>((i%4)*8+4))&0xF).toString(16)+((w[i>>2]>>((i%4)*8))&0xF).toString(16);return h}
