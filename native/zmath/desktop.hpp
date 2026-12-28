// Generated from desktop.zm by ZMath Code 0.1.9-preview.1 and export_desktop.py.
// Adapted for C++17 embedding. See ZMath-Code/PORTABLE-NOTICE.txt.
#pragma once
#include <cstdint>
namespace zchip_desktop {
using I = std::int64_t;
using U = std::uint64_t;
/* V14 table by Shafaet Brady Hussain, CC BY 4.0 https://doi.org/10.5281/zenodo.25464668 */
static const unsigned short W[32]={
3629,
7257,
6325,
4461,
733,
1465,
2929,
5857,
6458,
2894,
4002,
1658,
5578,
4782,
7270,
502,
15882,
9114,
11602,
10806,
14726,
12382,
13490,
9926,
10525,
13453,
14917,
15649,
11921,
10057,
9125,
12753,
};
static const unsigned int tags[64]={
0,0,1016496,0,0,0,0,673656,
1001595,0,0,232288,0,691635,413352,0,
0,954746,643709,185257,742578,0,464481,792501,
0,465326,0,285539,187494,0,106155,0,
0,942516,0,861049,763004,0,583345,0,
256170,584062,0,306093,863414,404834,93797,0,
0,635319,357036,0,816255,0,0,46948,
374887,0,0,0,0,32175,0,0,
};
static inline I word(I x){if((U)x>=32)return -1;return W[x];}
static inline I readrank(I x){
    unsigned t=tags[((U)x>>2)&63];
    return t && (I)(t>>6)==x ? (I)(t&31) : -1;
}
static inline I valid(I x){return readrank(x)>=0;}
static inline I dec(I x){I r=readrank(x);if(r<0)return -1;return r;}
static inline I divop(I a,I b,int op){
 if(!b)return -1;
 if(a==INT64_MIN&&b==-1)return op<2?a:0;
 I q=a/b,r=a%b,adjust=r&&((a<0)!=(b<0));
 return op==0?q:op==1?q-adjust:op==2?r:adjust?r+b:r;
}
static inline I zm_popcount(I x){
    U v=(U)x; I n=0; for(;v;v&=v-1)n++; return n;
}
static inline I map_pixel(I r0,I r1,I r2){
I r3={0};
I r4={0};
I r5={0};
I r6={0};
I r7={0};
I r8={0};
I r9={0};
I r10={0};
I r11={0};
I r12={0};
I r13={0};
I r14={0};
I r15={0};
I r16={0};
I r17={0};
I r18={0};
I r19={0};
I r20={0};
I r21={0};
I r22={0};
I r23={0};
I r24={0};
I r25={0};
I r26={0};
L0:
r3=(I)UINT64_C(0);
r4=r0<r3;
r5=(I)UINT64_C(1);
if(r4)goto L6;
L4:
r6=r0>=r1;
r5=!!r6;
L6:
if(!r5)goto L10;
L7:
r7=(I)UINT64_C(1);
r8=(I)(-(U)r7);
return r8;
L10:
r9=(I)UINT64_C(2147483647);
r10=r1>r9;
r11=(I)UINT64_C(1);
if(r10)goto L17;
L14:
r12=(I)UINT64_C(1);
r13=r2<r12;
r11=!!r13;
L17:
r14=(I)UINT64_C(1);
if(r11)goto L22;
L19:
r15=(I)UINT64_C(2147483647);
r16=r2>r15;
r14=!!r16;
L22:
if(!r14)goto L26;
L23:
r17=(I)UINT64_C(1);
r18=(I)(-(U)r17);
return r18;
L26:
r19=(I)UINT64_C(2);
r20=(I)((U)r19*(U)r0);
r21=(I)UINT64_C(1);
r22=(I)((U)r20+(U)r21);
r23=(I)((U)r22*(U)r2);
r24=(I)UINT64_C(2);
r25=(I)((U)r24*(U)r1);
r26=divop(r23,r25,0);
return r26;
}
static inline I call_overlap(I r0,I r1){
I r2={0};
I r3={0};
I r4={0};
I r5={0};
I r6={0};
I r7={0};
I r8={0};
I r9={0};
I r10={0};
I r11={0};
I r12={0};
I r13={0};
I r14={0};
I r15={0};
I r16={0};
I r17={0};
I r18={0};
I r19={0};
I r20={0};
L0:
r2=(I)UINT64_C(0);
r3=r0<r2;
r4=(I)UINT64_C(1);
if(r3)goto L6;
L4:
r5=r0>r1;
r4=!!r5;
L6:
r6=(I)UINT64_C(1);
if(r4)goto L11;
L8:
r7=(I)UINT64_C(2147483647);
r8=r1>r7;
r6=!!r8;
L11:
if(!r6)goto L15;
L12:
r9=(I)UINT64_C(1);
r10=(I)(-(U)r9);
return r10;
L15:
r11=(I)UINT64_C(8);
r12=r0>=r11;
r13=(I)UINT64_C(0);
if(!r12)goto L25;
L19:
r14=(I)UINT64_C(10);
r15=(I)((U)r0*(U)r14);
r16=(I)UINT64_C(7);
r17=(I)((U)r1*(U)r16);
r18=r15>=r17;
r13=!!r18;
L25:
if(!r13)goto L28;
L26:
r19=(I)UINT64_C(1);
return r19;
L28:
r20=(I)UINT64_C(0);
return r20;
}
static inline I encode_payload(I r0){
I r1={0};
I r2={0};
I r3={0};
I r4={0};
I r5={0};
I r6={0};
I r7={0};
I r8={0};
L0:
r1=(I)UINT64_C(0);
r2=r0<r1;
r3=(I)UINT64_C(1);
if(r2)goto L7;
L4:
r4=(I)UINT64_C(31);
r5=r0>r4;
r3=!!r5;
L7:
if(!r3)goto L11;
L8:
r6=(I)UINT64_C(1);
r7=(I)(-(U)r6);
return r7;
L11:
r8=word(r0);
return r8;
}
static inline I read_payload(I r0){
I r1={0};
I r2={0};
I r3={0};
I r4={0};
I r5={0};
I r6={0};
I r7={0};
I r8={0};
I r9={0};
I r10={0};
I r11={0};
I r12={0};
I r13={0};
L0:
r1=(I)UINT64_C(0);
r2=r0<r1;
r3=(I)UINT64_C(1);
if(r2)goto L7;
L4:
r4=(I)UINT64_C(16383);
r5=r0>r4;
r3=!!r5;
L7:
if(!r3)goto L11;
L8:
r6=(I)UINT64_C(1);
r7=(I)(-(U)r6);
return r7;
L11:
r8=valid(r0);
r9=(I)UINT64_C(0);
r10=r8==r9;
if(!r10)goto L18;
L15:
r11=(I)UINT64_C(1);
r12=(I)(-(U)r11);
return r12;
L18:
r13=dec(r0);
return r13;
}
static inline I exchange_signed(I r0){
I r1={0};
I r2={0};
I r3={0};
I r4={0};
I r5={0};
I r6={0};
I r7={0};
I r8={0};
I r9={0};
I r10={0};
I r11={0};
L0:
r1=read_payload(r0);
r2=r1;
r3=(I)UINT64_C(0);
r4=r2<r3;
if(!r4)goto L8;
L5:
r5=(I)UINT64_C(1);
r6=(I)(-(U)r5);
return r6;
L8:
r7=(I)UINT64_C(16);
r8=(I)((U)r2+(U)r7);
r9=(I)UINT64_C(32);
r10=divop(r8,r9,2);
r11=encode_payload(r10);
return r11;
}
static inline I call_fragment(I r0,I r1){
I r2={0};
I r3={0};
I r4={0};
I r5={0};
I r6={0};
I r7={0};
I r8={0};
I r9={0};
I r10={0};
I r11={0};
I r12={0};
I r13={0};
I r14={0};
I r15={0};
I r16={0};
I r17={0};
I r18={0};
I r19={0};
I r20={0};
L0:
r2=(I)UINT64_C(0);
r3=r0<r2;
r4=(I)UINT64_C(1);
if(r3)goto L6;
L4:
r5=r0>r1;
r4=!!r5;
L6:
r6=(I)UINT64_C(1);
if(r4)goto L11;
L8:
r7=(I)UINT64_C(2147483647);
r8=r1>r7;
r6=!!r8;
L11:
if(!r6)goto L15;
L12:
r9=(I)UINT64_C(1);
r10=(I)(-(U)r9);
return r10;
L15:
r11=(I)UINT64_C(4);
r12=r0>=r11;
r13=(I)UINT64_C(0);
if(!r12)goto L25;
L19:
r14=(I)UINT64_C(5);
r15=(I)((U)r0*(U)r14);
r16=(I)UINT64_C(4);
r17=(I)((U)r1*(U)r16);
r18=r15>=r17;
r13=!!r18;
L25:
if(!r13)goto L28;
L26:
r19=(I)UINT64_C(1);
return r19;
L28:
r20=(I)UINT64_C(0);
return r20;
}
static inline I call_reset(I r0,I r1){
I r2={0};
I r3={0};
I r4={0};
I r5={0};
I r6={0};
I r7={0};
I r8={0};
I r9={0};
I r10={0};
I r11={0};
I r12={0};
I r13={0};
I r14={0};
I r15={0};
I r16={0};
I r17={0};
L0:
r2=(I)UINT64_C(0);
r3=r0<r2;
r4=(I)UINT64_C(1);
if(r3)goto L7;
L4:
r5=(I)UINT64_C(3);
r6=r0>r5;
r4=!!r6;
L7:
r7=(I)UINT64_C(1);
if(r4)goto L12;
L9:
r8=(I)UINT64_C(0);
r9=r1<r8;
r7=!!r9;
L12:
r10=(I)UINT64_C(1);
if(r7)goto L16;
L14:
r11=r1>r0;
r10=!!r11;
L16:
if(!r10)goto L20;
L17:
r12=(I)UINT64_C(1);
r13=(I)(-(U)r12);
return r13;
L20:
r14=(I)UINT64_C(2);
r15=r1>=r14;
if(!r15)goto L25;
L23:
r16=(I)UINT64_C(1);
return r16;
L25:
r17=(I)UINT64_C(0);
return r17;
}
static inline I bit_distance(I r0,I r1){
I r2={0};
I r3={0};
I r4={0};
I r5={0};
I r6={0};
I r7={0};
I r8={0};
I r9={0};
I r10={0};
I r11={0};
I r12={0};
I r13={0};
I r14={0};
I r15={0};
I r16={0};
L0:
r2=(I)UINT64_C(0);
r3=r0<r2;
r4=(I)UINT64_C(1);
if(r3)goto L7;
L4:
r5=(I)UINT64_C(16383);
r6=r0>r5;
r4=!!r6;
L7:
r7=(I)UINT64_C(1);
if(r4)goto L12;
L9:
r8=(I)UINT64_C(0);
r9=r1<r8;
r7=!!r9;
L12:
r10=(I)UINT64_C(1);
if(r7)goto L17;
L14:
r11=(I)UINT64_C(16383);
r12=r1>r11;
r10=!!r12;
L17:
if(!r10)goto L21;
L18:
r13=(I)UINT64_C(1);
r14=(I)(-(U)r13);
return r14;
L21:
r15=r0^r1;
r16=zm_popcount(r15);
return r16;
}
static inline I mixed_product(I r0,I r1){
I r2={0};
I r3={0};
I r4={0};
I r5={0};
I r6={0};
I r7={0};
I r8={0};
I r9={0};
I r10={0};
I r11={0};
I r12={0};
I r13={0};
I r14={0};
I r15={0};
I r16={0};
I r17={0};
I r18={0};
I r19={0};
I r20={0};
I r21={0};
L0:
r2=read_payload(r0);
r3=r2;
r4=read_payload(r1);
r5=r4;
r6=(I)UINT64_C(0);
r7=r3<r6;
r8=(I)UINT64_C(1);
if(r7)goto L11;
L8:
r9=(I)UINT64_C(0);
r10=r5<r9;
r8=!!r10;
L11:
if(!r8)goto L14;
L12:
r11=(I)UINT64_C(257);
return r11;
L14:
r12=(I)UINT64_C(16);
r13=r3>=r12;
if(!r13)goto L23;
L17:
r14=(I)UINT64_C(32);
r15=(I)((U)r3-(U)r14);
r16=(I)UINT64_C(16);
r17=(I)((U)r5-(U)r16);
r18=(I)((U)r15*(U)r17);
return r18;
L23:
r19=(I)UINT64_C(16);
r20=(I)((U)r5-(U)r19);
r21=(I)((U)r3*(U)r20);
return r21;
}
static inline I voice_level(I r0,I r1,I r2,I r3,I r4){
I r5={0};
I r6={0};
I r7={0};
I r8={0};
I r9={0};
I r10={0};
I r11={0};
I r12={0};
I r13={0};
I r14={0};
I r15={0};
I r16={0};
I r17={0};
I r18={0};
I r19={0};
I r20={0};
I r21={0};
I r22={0};
I r23={0};
I r24={0};
I r25={0};
I r26={0};
I r27={0};
I r28={0};
I r29={0};
I r30={0};
I r31={0};
I r32={0};
I r33={0};
I r34={0};
I r35={0};
I r36={0};
I r37={0};
I r38={0};
I r39={0};
I r40={0};
I r41={0};
I r42={0};
I r43={0};
I r44={0};
I r45={0};
I r46={0};
I r47={0};
I r48={0};
I r49={0};
I r50={0};
I r51={0};
L0:
r5=(I)UINT64_C(0);
r6=r4<r5;
r7=(I)UINT64_C(1);
if(r6)goto L7;
L4:
r8=(I)UINT64_C(1024);
r9=r4>r8;
r7=!!r9;
L7:
if(!r7)goto L11;
L8:
r10=(I)UINT64_C(1);
r11=(I)(-(U)r10);
return r11;
L11:
r12=read_payload(r0);
r13=r12;
r14=read_payload(r1);
r15=r14;
r16=read_payload(r2);
r17=r16;
r18=read_payload(r3);
r19=r18;
r20=(I)UINT64_C(0);
r21=r13<r20;
r22=(I)UINT64_C(1);
if(r21)goto L26;
L23:
r23=(I)UINT64_C(0);
r24=r15<r23;
r22=!!r24;
L26:
r25=(I)UINT64_C(1);
if(r22)goto L31;
L28:
r26=(I)UINT64_C(0);
r27=r17<r26;
r25=!!r27;
L31:
r28=(I)UINT64_C(1);
if(r25)goto L36;
L33:
r29=(I)UINT64_C(0);
r30=r19<r29;
r28=!!r30;
L36:
if(!r28)goto L40;
L37:
r31=(I)UINT64_C(1);
r32=(I)(-(U)r31);
return r32;
L40:
r33=(I)UINT64_C(5);
r34=(I)((U)r33*(U)r15);
r35=(I)((U)r13+(U)r34);
r36=(I)UINT64_C(2);
r37=(I)((U)r36*(U)r17);
r38=(I)((U)r35+(U)r37);
r39=r38;
r40=(I)UINT64_C(5);
r41=(I)((U)r40*(U)r17);
r42=(I)((U)r15+(U)r41);
r43=(I)UINT64_C(2);
r44=(I)((U)r43*(U)r19);
r45=(I)((U)r42+(U)r44);
r46=r45;
r47=(I)UINT64_C(1024);
r48=(I)((U)r47-(U)r4);
r49=(I)((U)r39*(U)r48);
r50=(I)((U)r46*(U)r4);
r51=(I)((U)r49+(U)r50);
return r51;
}
static inline I control_coverage(I r0,I r1){
I r2={0};
I r3={0};
I r4={0};
I r5={0};
I r6={0};
I r7={0};
I r8={0};
I r9={0};
I r10={0};
I r11={0};
I r12={0};
I r13={0};
I r14={0};
I r15={0};
I r16={0};
L0:
r2=(I)UINT64_C(0);
r3=r0<r2;
r4=(I)UINT64_C(1);
if(r3)goto L6;
L4:
r5=r0>r1;
r4=!!r5;
L6:
r6=(I)UINT64_C(1);
if(r4)goto L11;
L8:
r7=(I)UINT64_C(1);
r8=r1<r7;
r6=!!r8;
L11:
r9=(I)UINT64_C(1);
if(r6)goto L16;
L13:
r10=(I)UINT64_C(2147483647);
r11=r1>r10;
r9=!!r11;
L16:
if(!r9)goto L20;
L17:
r12=(I)UINT64_C(1);
r13=(I)(-(U)r12);
return r13;
L20:
r14=(I)UINT64_C(100);
r15=(I)((U)r14*(U)r0);
r16=divop(r15,r1,0);
return r16;
}
}
