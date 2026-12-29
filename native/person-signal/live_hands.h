// Skinned finger, palm, wrist and sleeve geometry for the live call.
// Model units are millimetres in the hand and frame heights in the room.
// +z faces the caller. Both hands share one depth buffer, including on claps.
#include <algorithm>
#include "fingers.h"

namespace live_hands {
constexpr int W=1088, H=800, sides=14;
constexpr float pi=3.14159265f;
using V=live_portrait::V3;
inline float sat(float f){return std::max(0.f,std::min(f,1.f));}
inline float lerp(float a,float b,float t){return a+(b-a)*t;}
inline V along(V a,V b,float t){return a+(b-a)*t;}
inline float sq(float x){return x*x;}
// Integer specular exponents avoid a general power call per vertex.
template<unsigned N> inline float power(float x){
    float half=power<N/2>(x);
    return (N&1)?half*half*x:half*half;
}
template<> inline float power<1>(float x){return x;}
inline float bell(float x){return sq(std::max(0.f,1.f-x*x));}
inline int byte(float x){return std::max(0,std::min(255,int(x+.5f)));}
inline uint32_t rgb(float r,float g,float b){
    return 0xff000000u | (byte(r)<<16) | (byte(g)<<8) | byte(b);
}
struct Vertex {
    float x,y,z,u,v,m,s,r,seam;
    Vertex operator-(const Vertex& b)const{
        return {x-b.x,y-b.y,z-b.z,u-b.u,v-b.v,m-b.m,s-b.s,r-b.r,seam-b.seam};
    }
};
enum Material { SKIN, LEATHER, JACKET, CLOTH, CUFF, BAND };
struct Scene {
    uint32_t *pixels;
    float *depth;
    const uint32_t *atlas;
    const uint32_t *coat;
    bool hood;
    int x0,x1,y0;
    uint16_t limits[(H/8)*2];

    void cover(int row,int first,int end){
        uint16_t* range=limits+row*2;
        if(!range[1] || first<range[0])range[0]=uint16_t(first);
        if(end>range[1])range[1]=uint16_t(end);
    }
    Vertex shade(V a,V n,float u,float v,float ao,Material mat,float seam=0)const{
        // A large neutral softbox, warm bounce and two grazing lights.
        float l=n.dot({hood?-.46f:.56f,.503f,.658f});
        float glint=sat(n.dot({hood?-.255f:.327f,.277f,.902f}));
        float facing=n.x*live_portrait::limit(9.f*a.x,-1.f,1.f);
        float rim=sq(sat(.27f+.72f*facing+.22f*n.y-.29f*n.z));
        float f=1.f/(1.f-a.z/3.45f);
        float x=W*.5f+H*a.x*f, y=H*(.52f-(a.y-.48f)*f);
        float m,s;
        if(mat==SKIN){
            // Broad key and wrap lighting. The atlas contains the small
            // creases and pores already, so keep the specular lobe soft.
            m=(.34f+.64f*sat(.736f*l+.32f)+.025f*n.y)*ao;
            s=(9.f*power<17>(glint)+2.5f*sq(sat(n.z)))*ao;
            rim*=a.x<0?73:56;
        } else {
            float gloss=mat==CLOTH?power<14>(glint):power<29>(glint);
            float strip=power<43>(sat(n.dot({.63f,.29f,.719f})));
            if(mat==LEATHER){
                m=(.22f+.54f*sat(l*.74f+.32f))*ao;
                s=(21.f*gloss+19.f*strip)*ao;
                rim*=146;
            } else if(mat==CUFF){
                m=(.36f+.63f*sat(l*.72f+.31f))*ao*209.f;
                s=9.f*gloss; rim*=55;
            } else {
                m=(.37f+.63f*sat(.69f*l+.27f))*ao*(mat==JACKET?29.f:mat==BAND?12.f:24.f);
                s=(mat==JACKET?50.f:mat==BAND?24.f:12.f)*(gloss+.54f*strip)*ao;
                rim*=mat==CLOTH?108:mat==JACKET?65:27;
            }
        }
        return {x,y,a.z,u,v,m,s,rim*ao,seam};
    }
    // UVs stay attached to the skin. Ridges, flexion creases and highlights
    // follow the changing normals of each section around the joint.
    void triangle(const Vertex &a,const Vertex &b,const Vertex &c,Material mat,float winding){
        const Vertex d=b-a,e=c-a;
        float area=d.x*e.y-d.y*e.x;
        // Only sealed tubes have a single visible winding. Open
        // surfaces keep both faces to preserve their silhouettes.
        if((winding?area*winding:std::fabs(area))<.001f)return;
        float inv=1.f/area;
        int left=std::max(0,int(std::min({a.x,b.x,c.x})));
        int right=std::min(W-1,int(std::max({a.x,b.x,c.x})));
        int top=std::max(0,int(std::min({a.y,b.y,c.y})));
        int last=std::min(H-1,int(std::max({a.y,b.y,c.y})));
        if(top>last||left>right)return;
        x0=std::min(left,x0);x1=std::max(right,x1);y0=std::min(top,y0);
        for(int tile=top/8;tile<=last/8;tile++)cover(tile,left,right+1);
        for(int y=top;y<=last;y++){
            float Y=y+.5f-a.y;
            float i=((left+.5f-a.x)*e.y-Y*e.x)*inv;
            float j=(Y*d.x-(left+.5f-a.x)*d.y)*inv;
            for(int x=left;x<=right;x++,i+=e.y*inv,j-=d.y*inv){
                if(i<-.0002f||j<-.0002f||i+j>1.0002f)continue;
                int k=y*W+x;
                float z=a.z+d.z*i+e.z*j;
                float gap=z-depth[k];
                if(gap<0)continue;
                depth[k]=z;
                float m=a.m+d.m*i+e.m*j;
                float s=a.s+d.s*i+e.s*j;
                float edge=a.r+d.r*i+e.r*j;
                float u=a.u+d.u*i+e.u*j;
                float v=a.v+d.v*i+e.v*j;
                float red,green,blue;
                if(mat==SKIN||mat==LEATHER){
                    uint32_t colour=live_portrait::tex(atlas,1122,1402,u,v);
                    // Keep seams inside their UV islands at the thumb saddle
                    // and finger webs, even with the fist completely closed.
                    int cr=(colour>>16)&255,cb=colour&255;
                    if(mat==SKIN&&cr-cb<22)colour=live_portrait::tex(atlas,1122,1402,230+std::fmod(u,43.f),358+std::fmod(v,40.f));
                    if(mat==LEATHER&&cr>104)colour=live_portrait::mix(colour,0xff35363bu,unsigned(256*sat((cr-104.f)/24.f)));
                    float join=sat(a.seam+d.seam*i+e.seam*j);
                    colour=live_portrait::mix(colour,mat==SKIN?0xffd99c82u:0xff292b32u,unsigned(180*join));
                    red=float((colour>>16)&255)*m; green=float((colour>>8)&255)*m;
                    blue=float(colour&255)*m;
                    if(mat==SKIN){
                        // Soft warm transmission in shadow, cooler fill from the
                        // opposite side. Preserve the skin's own colour variation.
                        float wrap=sat(1.f-m);
                        red=red*.987f+17.f*wrap;
                        green=green*.981f+5.f*wrap;
                        blue=blue*.974f+8.f*wrap;
                    }
                }else if(mat==JACKET||mat==CLOTH){
                    uint32_t cloth=live_portrait::tex(coat,1254,1254,u,v);
                    float light=m*(mat==JACKET?.029f:.044f);
                    red=2+((cloth>>16)&255)*light;
                    green=3+((cloth>>8)&255)*light;
                    blue=(mat==JACKET?4.f:7.f)+(cloth&255)*light;
                    s*=.54f;
                }else{
                    float grain=float((int(13*u)^int(17*v))&7)*.52f-1.8f;
                    red=m*.88f+grain;green=m*.92f+grain;blue=m+grain;
                }
                // Blend the two studio lights as a moving finger crosses
                // the centreline instead of changing colour mid-triangle.
                float tint=sat(.5f+float(x-W/2)*(1.f/216));
                if(hood){
                    red+=edge*lerp(.69f,.22f,tint);
                    green+=edge*lerp(.21f,.65f,tint);
                    blue+=edge;
                }else{
                    red+=edge*lerp(.44f,1.f,tint);
                    green+=edge*lerp(.84f,.68f,tint);
                    blue+=edge*lerp(1.f,.37f,tint);
                }
                uint32_t lit=rgb(red+s,green+s,blue+s*1.035f);
                if(gap<.011f&&(mat==SKIN||mat==LEATHER))
                    lit=live_portrait::mix(lit,pixels[k],unsigned(158*(1-gap/.011f)));
                pixels[k]=lit;
            }
        }
    }
    struct Strip {
        Scene& scene;
        Material material;
        float winding;
        int row=0;
        Vertex rings[2][sides+1];
        Strip(Scene &scene, Material mat,float face=0):scene(scene),material(mat),winding(face){}
        void point(int i, Vertex a){rings[row%2][i]=a;}
        void finish(){
            if(row){
                auto *a=rings[1-row%2],*b=rings[row%2];
                for(int k=0;k<sides;k++){
                    scene.triangle(a[k],b[k],b[k+1],material,winding);
                    scene.triangle(a[k],b[k+1],a[k+1],material,winding);
                }
            }
            row++;
        }
    };
    // Sparse screen-space contact shadows at depth discontinuities. Use a
    // low-resolution occlusion mask to soften the shadow cast onto the coat.
    // Premultiplied coverage filter, including transparent silhouettes.
    static uint32_t blur(uint32_t a,uint32_t b,uint32_t c){
        const uint32_t m=0x00ff00ffu;
        uint32_t rb=(a&m)+2*(b&m)+(c&m)+0x00020002u;
        uint32_t ga=((a>>8)&m)+2*((b>>8)&m)+((c>>8)&m)+0x00020002u;
        return ((rb>>2)&m)|(((ga>>2)&m)<<8);
    }
    bool finish(){
        if(x1<x0)return true;
        static_assert(W==1088 && H==800,"Check filter_bands in fingers.zm");
        uint16_t ranges[(H/8)*2];
        zmi_fingers_ports ports={};
        ports.buf_coverage={limits,H/4,H/8,2,2};
        ports.buf_band={ranges,H/4,H/8,2,2};
        if(zmh_fingers_filter_bands(&ports).error)return false;
        int first=std::max(0,(y0-18)&~7);
        const int stride=W/8;
        float mask[(H/8+2)*(stride+2)]={};
        for(int y=first;y<H;y+=8){
            int left=ranges[2*(y/8)],right=ranges[2*(y/8)+1];
            for(int x=left;x<right;x+=8){
                int area=0;
                for(int b=0;b<8;b+=2)for(int a=0;a<8;a+=2)
                    area+=pixels[(y+b)*W+x+a]!=0;
                mask[(1+y/8)*(stride+2)+1+x/8]=area*(1.f/16);
            }
        }
        for(int y=first;y<H;y++){
            int left=ranges[2*(y/8)],right=ranges[2*(y/8)+1];
            float fy=(y%8)*.125f;
            for(int x=left;x<right;x++){
                int i=y*W+x;
                if(!pixels[i]){
                    int a=(y/8)*(stride+2)+x/8,b=a+stride+2;
                    float f=(x%8)*.125f;
                    float sh=lerp(lerp(mask[a],mask[a+1],f),lerp(mask[b],mask[b+1],f),fy);
                    pixels[i]=uint32_t(sh*60)<<24;
                }else if(x>5&&x<W-6&&y>6&&y<H-6){
                    // A continuous penumbra where fingers overlap, with more
                    // weight on the side of the key light. Hard thresholds
                    // produce marching black rings on a bending knuckle.
                    float z=depth[i]+.007f;
                    if(depth[i-5]<=z&&depth[i+5]<=z&&depth[i-5*W]<=z&&depth[i+5*W]<=z)continue;
                    float left=sat((depth[i-5]-z)*37),right=sat((depth[i+5]-z)*37);
                    float top=sat((depth[i-5*W]-z)*37),bottom=sat((depth[i+5*W]-z)*37);
                    float cover=(hood?left*25+right*12:left*11+right*24)+top*24+bottom*9;
                    if(cover>1)pixels[i]=live_portrait::mix(pixels[i],hood?0xff050819:0xff190b0b,unsigned(cover));
                }
            }
        }
        // Preserve each unfiltered scanline for symmetric, independent
        // output samples along both axes.
        uint32_t prev[W];
        for(int y=first;y<H;y++){
            int left=ranges[2*(y/8)],right=ranges[2*(y/8)+1];
            if(left==right)continue;
            auto *row=pixels+y*W;
            std::memcpy(prev+left,row+left,(right-left)*sizeof(uint32_t));
            row[left]=blur(prev[left],prev[left],prev[left+1]);
            for(int x=left+1;x<right-1;x++){
                row[x]=blur(prev[x-1],prev[x],prev[x+1]);
            }
        }
        std::memcpy(prev,pixels+first*W,W*sizeof(uint32_t));
        int previousLeft=0,previousRight=W;
        for(int y=first;y<H-1;y++){
            int left=ranges[2*(y/8)],right=ranges[2*(y/8)+1];
            // Re-entering a column after a narrower band must read the
            // transparent row directly above it, never an older hand.
            if(left<previousLeft)std::fill(prev+left,prev+std::min(right,previousLeft),0u);
            if(right>previousRight)std::fill(prev+std::max(left,previousRight),prev+right,0u);
            previousLeft=left;previousRight=right;
            auto *row=pixels+y*W;
            for(int x=left;x<right;x++){
                auto centre=row[x];
                row[x]=blur(prev[x],centre,row[x+W]);
                prev[x]=centre;
            }
        }
        return true;
    }
};

struct Hand {
    Scene& scene;
    const float* p;
    float mirror,scale;
    V wrist,X,Y,Z,fore;
    live_portrait::Sleeve chain;
    Material mat;
    // Signals: lift, projected x/y, depth, deviation, flexion, pronation,
    // fan, four finger extensions, thumb extension, thumbs up and pointing.
    Hand(Scene& s,const float* signals,float side):scene(s),p(signals),mirror(side),
        scale(s.hood?.00166f:.00175f),mat(s.hood?LEATHER:SKIN){
        chain.solve(scene.hood,p,side);
        wrist=chain.wrist;
        float c=std::cos(p[4]),r=std::sin(p[4]);
        V right={side*c,-r,0},up={side*r,c,0},front={0,0,1};
        X=right*std::cos(p[6])+front*std::sin(p[6]);
        V normal=front*std::cos(p[6])-right*std::sin(p[6]);
        Y=up*std::cos(p[5])+normal*std::sin(p[5]);
        Z=normal*std::cos(p[5])-up*std::sin(p[5]);
    }
    V rotate(V v)const{return X*v.x+Y*v.y+Z*v.z;}
    V world(V v)const{return wrist+rotate(v)*scale;}
    void palm(bool back){
        Scene::Strip strip(scene,mat);
        // Transport the palm frame to the elbow axis by the shortest
        // rotation. Projecting the thumb axis alone makes the whole wrist
        // twist under the cuff as the thumb points up.
        V axis=fore*(-1);
        float align=1+Y.dot(axis);
        V lateral=align>.001f?(X-(Y+axis)*(X.dot(axis)/align)).unit():X;
        V dorsal=lateral.cross(axis)*mirror;
        // Heel, metacarpal arch and tapered webbing. Palm pads fade into
        // the thumb saddle and individual knuckles at the distal crease.
        static const float widths[]={30,29.5f,30,34,39,42,44,44,44,44,43,42,40,34,21,.1f};
        static const float heights[]={-32,-14,0,10,21,33,45,55,66,76,83,89,93,97,101,103};
        static const float thick[]={21,20,18,18,19,20,20,19,18,16,15,14,12,9,5,.2f};
        for(int j=0;j<16;j++){
            float y=heights[j],cx=-4.7f*sat(y/48)+8*sat((y-82)/21);
            for(int i=0;i<=sides;i++){
                float t=pi*(float(i)/sides-.5f);
                float a=std::sin(t),b=std::cos(t)*(back?-1:1);
                float x=cx+widths[j]*a;
                float pad=bell((x-22)/30)*bell((y-38)/42);
                float outer=bell((x+29)/24)*bell((y-49)/39);
                float thickness=thick[j]+(back?0:7*pad+4*outer-3*bell((y-66)/25));
                float z=b*thickness-2.2f*sat(y/28);
                float slope=j==0?0:(thick[j-1]-thick[j])/(y-heights[j-1]);
                V n=V{a*.58f+(back?0:.19f*(x-22)/23*pad),slope,b}.unit();
                float u=back?859-x*2.47f:250+x*2.52f;
                float v=552-y*2.72f+(scene.hood?701:0);
                float shadow=back?1.f:1.f-(1-p[12])*.28f*pad-(1-p[9])*.28f*bell((y-66)/41);
                shadow*=1.f-.41f*sat((-y+2)/27);
                V pos=world({x,y,z}),normal=rotate(n);
                if(y<25){
                    float blend=live_portrait::smooth((25-y)/43);
                    V root=wrist+(lateral*x+axis*y+dorsal*z)*scale;
                    pos=along(pos,root,blend);
                    normal=along(normal,(lateral*a+dorsal*b).unit(),blend).unit();
                }
                strip.point(i,scene.shade(pos,normal,u,v,shadow,mat,sq(sq(a))));
            }
            strip.finish();
        }
    }
    struct Path {
        V point[4];
        float radius[4], flex;
        float u0,v0,u1,v1;
        int count;
        static int place(void* context, int64_t index, double x, double y, double z,
                         double radius, int64_t* ok){
            Path& path=*static_cast<Path*>(context);
            if(index!=path.count || index<0 || index>=4 || !(radius>0 && radius<=32) ||
               std::fabs(x)>256 || std::fabs(y)>256 || std::fabs(z)>256)return 0;
            path.point[index]={float(x),float(y),float(z)};
            path.radius[index]=float(radius);
            ++path.count;
            *ok=1;
            return 1;
        }
        bool solve(const float* pose,int slot,bool hood){
            const zmi_fingers_ports ports={this,place,{},{}};
            count=0;
            const zmh_result solved=slot==4 ?
                zmh_fingers_thumb(&ports,pose[6],pose[7],pose[12],pose[13],pose[9],pose[10],pose[14]) :
                zmh_fingers_finger(&ports,slot,hood,pose[7],pose[8+slot],pose[14]);
            if(solved.error || count!=4 || solved.real<0 || solved.real>1)return false;
            flex=float(solved.real);
            return true;
        }
        V at(float t)const{
            // Short Hermite arcs round the joints, without shortening the
            // distal phalanx or flattening a curled fingertip.
            int i=std::min(2,int(t));
            float f=t-i;
            V a=point[i],b=point[i+1];
            V left=i?(b-point[i-1])*.5f:b-a;
            V right=i<2?(point[i+2]-a)*.5f:b-a;
            return along(a,b,f*f*(3-2*f))+left*(f*sq(1-f))-right*(sq(f)*(1-f));
        }
    };
    void digit(const Path &path,bool thumb,bool back,float flex){
        Scene::Strip strip(scene,mat,(thumb==back?mirror:-mirror));
        V root=(path.point[1]-path.point[0]).unit();
        V tangent=(path.point[3]-path.point[2]).unit();
        V side=thumb?V{-.68f,.74f,.0f}:V{1,0,0};
        float previousRadius=0;
        const float uvx=path.u1-path.u0,uvy=path.v1-path.v0;
        float inv=1/std::sqrt(uvx*uvx+uvy*uvy);
        float lengths[3],cumulative[4]={};
        for(int j=0;j<3;j++){
            V d=path.point[j+1]-path.point[j];
            lengths[j]=std::sqrt(d.dot(d));
            cumulative[j+1]=cumulative[j]+lengths[j];
        }
        // A rounded root seats each knuckle inside the palm when viewed
        // edge-on, including during the lift and a tightly folded fist.
        for(int step=-3;step<=25;step++){
            float t=std::max(0.f,std::min(3.f,step/7.f));
            int j=std::min(2,int(t));
            float f=t-j;
            V dir=(path.at(std::min(3.f,t+.11f))-path.at(std::max(0.f,t-.11f))).unit();
            // Parallel transport avoids twisting the material around bent joints.
            side=(side-dir*side.dot(dir)).unit();
            V out=side.cross(dir).unit()*(thumb?-1.f:1.f);
            // Opposition rolls the thumb around its axis. Transport the
            // original frame to the next ring, twisting only this section.
            // The nail stays on the dorsal surface throughout the motion.
            V across=side;
            if(thumb){
                float twist=flex*(.51f+1.37f*sat((t-.15f)/1.8f));
                float c=std::cos(twist),s=std::sin(twist);
                across=side*c-out*s;
                out=out*c+side*s;
            }
            float tip=step<0?step*pi/6.f:std::max(0,step-21)*pi*.125f;
            float cap=std::sin(tip)*(step<0?path.radius[0]:path.radius[3]);
            V centre=path.at(t)+(step<0?root:tangent)*cap;
            float r=lerp(path.radius[j],path.radius[j+1],f);
            float joints=bell((t-1)/.36f)+bell((t-2)/.32f);
            r*=1+.029f*joints+.044f*bell((t-2.63f)/.43f);
            float dr=step>0?(previousRadius-r)*.091f:0.f;
            previousRadius=r;
            float along=(cumulative[j]+lengths[j]*f+std::max(0.f,cap))/(cumulative[3]+path.radius[3]);
            for(int i=0;i<=sides;i++){
                float angle=pi*(float(i)/sides-.5f);
                float a=std::sin(angle),b=std::cos(angle)*(back?-1:1);
                float h=std::cos(tip);
                V radial=across*a+out*b;
                float pad=bell((t-2.61f)/.6f)*sat(b);
                float soft=1.f-.042f*joints*sat(b)+.086f*pad;
                V pos=centre+(across*a+out*(b*soft))*(h*r);
                V normal=(radial*h+dir*(std::sin(tip)+dr*h)).unit();
                float width=(thumb?17.f:std::min(22.5f,2.27f*r))*a*h;
                float u=lerp(path.u0,path.u1,along)-width*uvy*inv*(back?-1.f:1.f)*(thumb?-1.f:1.f);
                float v=lerp(path.v0,path.v1,along)+width*uvx*inv*(back?-1.f:1.f)*(thumb?-1.f:1.f);
                float ao=(.965f+.035f*sat(t*2))*(1-.032f*joints*(back?.3f:1.f));
                if(!thumb && !back)ao*=1.f-.24f*flex*sat(t);
                strip.point(i,scene.shade(world(pos),rotate(normal),u,v+(scene.hood?701:0),ao,mat,sq(sq(a))));
            }
            strip.finish();
        }
    }
    void fingers(Path* paths){
        // Palm and back texture coordinates, radial to ulnar. The skeleton
        // and the direction of thumb opposition come from fingers.zm.
        static const float maps[2][4][4]={
            {{332,267,357,57},{260,259,267,16},{198,270,187,46},{140,297,91,128}},
            {{774,267,744,55},{847,260,840,17},{913,271,919,51},{971,302,1011,134}}};
        for(int k=0;k<4;k++){
            Path& path=paths[k];
            for(int b=0;b<2;b++){
                const float* q=maps[b][k];
                path.u0=q[0];path.v0=q[1];path.u1=q[2];path.v1=q[3];
                digit(path,false,b,path.flex);
            }
        }
        Path& thumb=paths[4];
        for(int b=0;b<2;b++){
            thumb.u0=b?738:381;thumb.v0=440;thumb.u1=b?613:507;thumb.v1=309;
            digit(thumb,true,b,thumb.flex);
        }
    }
    void forearm(){
        V axis=(chain.elbow-wrist).unit();
        fore=axis;
        V side=axis.cross({0,0,1}).unit();
        V front=side.cross(axis);
        // Blend wrist flexion into a small forearm socket, then shirt and coat.
        for(int layer=1;layer<3;layer++){
            Material kind=layer==2?(scene.hood?CLOTH:JACKET):scene.hood?CUFF:BAND;
            Scene::Strip strip(scene,kind);
            int steps=layer==2?44:9;
            for(int j=0;j<=steps;j++){
                float t=float(j)/steps;
                float length=layer==2?.063f+t*.54f:.032f+t*.067f;
                float r=layer==2?.084f+.046f*t:.063f+.013f*t;
                if(j==0)r=layer==1?.028f:.061f;
                for(int i=0;i<=sides;i++){
                    float angle=2*pi*i/sides;
                    float x=std::sin(angle),z=std::cos(angle);
                    V radial=side*x+front*z;
                    float fold=(t+.076f*x+.044f*z+.016f*std::sin(14*t))*22;
                    float bunch=bell((t-.24f)/.28f)+.68f*t;
                    float ridge=layer==2?.0038f*bunch*(std::sin(fold)+.37f*std::sin(2.3f*fold)):
                                      .0006f*std::cos(angle*4);
                    float bevel=j==1?.0016f:0.f;
                    V n=(radial-axis*(layer==2?.30f*bunch*std::cos(fold):.035f)).unit();
                    if(!j)n=(radial-axis*.86f).unit();
                    // A slightly oblique, flattened cuff fits the wrist. Cast
                    // its shadow on the sleeve and soften the rolled edge.
                    float press=layer==2?.045f:.127f;
                    V pos=wrist+axis*(length+.0045f*x*(1.f-t))+
                          radial*((r+ridge+bevel)*(1.f-press*sq(z)));
                    float ao=j==0?.21f:layer==2?
                        (.91f+.09f*std::sin(fold))*(1.f-.36f*t):.94f-.23f*t;
                    if(j==1)ao*=.85f;
                    float u=(scene.hood?941.f:313.f)+299*x*mirror;
                    float v=9.f+t*1239.f;
                    strip.point(i,scene.shade(pos,n,u,v,ao,kind));
                }
                strip.finish();
            }
        }
    }
    bool render(){
        // Never draw a partially evaluated joint chain.
        Path paths[5];
        for(int k=0;k<5;k++)if(!paths[k].solve(p,k,scene.hood))return false;
        forearm();
        palm(false);palm(true);
        fingers(paths);
        return true;
    }
};
}

EXPORT int zero_live_arms(uint32_t* dst,float* depth,int width,int height,
                          const uint32_t* tex,int texW,int texH,const uint32_t* coat,int coatW,int coatH,
                          int hood,const float* pose,int n){
    using namespace live_hands;
    if(!dst||!depth||!tex||!pose||n!=30||width!=W||height!=H||texW!=1122||texH!=1402
       || !coat||coatW!=1254||coatH!=1254)return 0;
    for(int i=0;i<n;i++){
        if(!std::isfinite(pose[i])||std::fabs(pose[i])>3.2f)return 0;
        int k=i%15;
        if((k==0||k>=8)&&(pose[i]<0||pose[i]>1))return 0;
        if(k==3&&(pose[i]<.1f||pose[i]>.94f))return 0;
    }
    std::memset(dst,0,sizeof(uint32_t)*W*H);
    std::fill(depth,depth+W*H,-2.f);
    Scene renderer{dst,depth,tex,coat,hood!=0,W,0,H,{}};
    if(pose[0]>.001f && !Hand(renderer,pose,1.f).render())return 0;
    if(pose[15]>.001f){
        // The arms share depth even when they cross. Filter disjoint
        // regions independently only if the 8-pixel shadow tiles and the
        // blur margins cannot overlap.
        Scene other{dst,depth,tex,coat,hood!=0,W,0,H,{}};
        if(!Hand(other,pose+15,-1.f).render())return 0;
        if(other.x0>renderer.x1+64){
            if(!other.finish())return 0;
        }else{
            renderer.x0=std::min(renderer.x0,other.x0);
            renderer.x1=std::max(renderer.x1,other.x1);
            renderer.y0=std::min(renderer.y0,other.y0);
            for(int i=0;i<H/8;i++){
                const auto* range=other.limits+2*i;
                if(range[1])renderer.cover(i,range[0],range[1]);
            }
        }
    }
    return renderer.finish()?1:0;
}
