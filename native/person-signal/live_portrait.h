// Perspective texture projection for the two call characters. The calibrated
// front view supplies albedo. Neck, clavicles and spine have separate joints.
// All state lives on the caller's clock, no decoder or global mutable state.
namespace live_portrait {
using namespace zero_face;
struct V3 { float x,y,z; };
struct Rotation {
    float cx,sx,cy,sy,cz,sz;
    Rotation(float pitch,float yaw,float roll):
        cx(std::cos(pitch)),sx(std::sin(pitch)),cy(std::cos(yaw)),sy(std::sin(yaw)),
        cz(std::cos(roll)),sz(std::sin(roll)) {}
    V3 inverse(V3 v) const {
        float x=cz*v.x+sz*v.y, y=cz*v.y-sz*v.x;
        float z=sy*x+cy*v.z;
        return {cy*x-sy*v.z,cx*y+sx*z,cx*z-sx*y};
    }
};
inline float sq(float n) { return n*n; }
inline float fall(float t) { return 1.f-smooth(t); }
inline float oval(float x,float y,float rx,float ry) {
    return std::sqrt(std::max(0.f,1.f-sq(x/rx)-sq(y/ry)));
}
struct UV { float x,y; };
struct Bust {
    bool hood;
    const float* p;
    Rotation neck,spine;
    float w,h;
    Bust(bool zero,const float* pose,int width,int height):
        hood(zero),p(pose),neck(p[1],p[0],p[2]),
        spine(p[3],p[4],p[5]),w(float(width)),h(float(height)) {}
    UV trace(float u,float v) const {
        // Work in units of frame height. The table and edges of the
        // photographic set are fixed, including when the speaker leans in.
        float x=(u-w*.5f)/h, y=v/h;
        float waist=hood?.86f:1.07f, pivot=hood?.376f:.495f;
        float body=fall((std::fabs(x)-.49f)/.18f)*fall((y-waist+.15f)/.15f);
        float top=smooth(y/.055f);
        float lower=smooth((y-.33f)/.34f);
        float head=fall((y-pivot-.02f)/.128f)*fall((std::fabs(x)-.191f)/.101f);
        float silhouette=fall((std::fabs(x)-(.21f+.29f*lower))/.15f);
        float fixed=body*silhouette*top;
        // A light shift of weight in the resting wrists follows shoulder
        // rotation. The lower edge of each glove stays planted on the desk.
        if(hood && y>.785f){
            float glove=smooth(1.f-sq(x/.277f)-sq((y-.875f)/.094f));
            u-=h*glove*(.18f*p[6]+.064f*p[4]+.06f*p[0]);
            v+=h*glove*(.37f*p[7]+.65f*p[8]+.026f*p[1]);
        }
        if(fixed<.001f)return {u,v};
        // The hood is a forward projecting fabric cowl. The human head
        // has a separately modelled brow, cheeks, nose and chin.
        float d;
        if(hood){
            float hoodWidth=.128f+.055f*smooth((y-.06f)/.31f);
            d=.149f*oval(x,y-.246f,hoodWidth,.23f)
              +.042f*oval(x,y-.315f,.187f,.135f);
        } else {
            d=.154f*oval(x+.008f,y-.294f,.210f,.296f)
              +.042f*oval(x-.006f,y-.380f,.047f,.082f)
              +.024f*oval(x-.003f,y-.51f,.112f,.080f)
              +.012f*oval(std::fabs(x)-.083f,y-.367f,.077f,.066f)
              +.011f*oval(x,y-.266f,.145f,.045f);
        }
        float chest=.154f*oval(x,y-.81f,.51f,.416f);
        float z=.048f+d*head+chest*(1-head);
        const float lens=2.12f;
        float distance=1-z/lens;
        // Cast through this screen sample into the moving chest and
        // neck volumes and project back into the rest camera.
        float tilt=fall((y-.51f)/.39f);
        V3 pos={x*distance-p[6]*tilt,(y-.45f)*distance+p[7]*tilt,z};
        float shoulder=oval(std::fabs(x)-.304f,y-.62f,.238f,.235f);
        pos.y+=shoulder*(.65f*p[7]+p[8]*(x>0?1.f:-1.f));
        pos.x-=shoulder*x*p[7]*1.8f;
        pos.y-=waist-.45f;
        pos=spine.inverse(pos);
        pos.y+=waist-.45f;
        float joint=pivot-.45f;
        V3 local=neck.inverse({pos.x,pos.y-joint,pos.z-.038f});
        pos.x+=head*(local.x-pos.x);
        pos.y+=head*(local.y+joint-pos.y);
        pos.z+=head*(local.z+.038f-pos.z);
        float k=lens/(lens-pos.z);
        float a=w*.5f+h*pos.x*k, b=h*(.45f+pos.y*k);
        if(!hood){
            float eye=a<522.f?464.4f:580.4f;
            float ey=a<522.f?246.8f:242.5f;
            float dx=a-eye,dy=b-ey;
            // Brow frontalis, cheek lift and the corners of the lips.
            b+=p[12]*smooth(1-sq(dx/53)-sq((dy+31)/24))*6.6f;
            float side=a-532.f;
            float cheek=smooth(1-sq((std::fabs(side)-50)/51)-sq((b-376)/54));
            b+=p[13]*cheek*7.f;
            a-=(side>0?1.f:-1.f)*p[13]*cheek*3.2f;
        }
        return {u+fixed*(a-u),v+fixed*(b-v)};
    }
};

// Packed bilinear filtering on Qt RGB32 pixels. Clamp both neighbours
// before dereferencing at the image boundary.
inline uint32_t mix(uint32_t a,uint32_t b,unsigned t){
    const uint32_t mask=0x00ff00ffu;
    uint32_t rb=(((a&mask)*(256-t)+(b&mask)*t)>>8)&mask;
    uint32_t g=(((a&0xff00u)*(256-t)+(b&0xff00u)*t)>>8)&0xff00u;
    return 0xff000000u|rb|g;
}
inline uint32_t tex(const uint32_t* data,int w,int h,float x,float y){
    x=limit(x,0.f,w-1.001f);y=limit(y,0.f,h-1.001f);
    int i=int(x),j=int(y);
    unsigned a=unsigned((x-i)*256),b=unsigned((y-j)*256);
    const uint32_t* s=data+j*w+i;
    return mix(mix(s[0],s[1],a),mix(s[w],s[w+1],a),b);
}
inline uint32_t eye(const uint32_t* face,const uint32_t* shut,float u,float v,const float* p){
    float x=u-(u<522?464.4f:580.4f), y=v-(u<522?246.8f:242.5f)+.04f*x;
    float lid=smooth(1-sq(x/40)-sq(y/26));
    float ball=smooth(1-sq(x/28)-sq(y/11.5f));
    float blink=limit(p[9],0,1);
    float sx=u-p[10]*ball,sy=v-p[11]*ball;
    // Upper lid covers the eye faster than the lower one rises. The
    // fully closed eyelid is the actor's own, sampled from a blink.
    float aperture=1-.82f*blink*lid;
    sy+=(y-2.f)*(1/aperture-1)*ball;
    uint32_t base=tex(face,1056,792,sx,sy);
    if(blink<.01f||lid<=0)return base;
    float opacity=blink*std::min(1.f,2.1f*lid);
    return mix(base,tex(shut,1056,792,u-1.25f,v+1.2f),unsigned(opacity*256));
}
}

EXPORT int zero_live_bust(uint32_t* dst,const uint32_t* src,const uint32_t* shut,
                          int w,int h,int hood,const float* pose,int n){
    using namespace live_portrait;
    if(!src||!dst||!pose||src==dst||n!=14)return 0;
    if(hood ? (w!=1152||h!=648) : (w!=1056||h!=792||!shut))return 0;
    for(int i=0;i<n;i++){
        if(!std::isfinite(pose[i])||std::fabs(pose[i])>(i<9?.29f:9.f))return 0;
    }
    Bust model(hood!=0,pose,w,h);
    const int step=8;
    UV grid[2][1152/step+1];
    for(int line=0;line<=h;line+=step){
        UV* bot=grid[(line/step)%2];
        UV* top=grid[1-(line/step)%2];
        for(int x=0;x<=w;x+=step)bot[x/step]=model.trace(float(x),float(line));
        if(!line)continue;
        for(int y=line-step;y<line;y++){
            float t=float(y-line+step)/step;
            UV a=top[0];
            for(int x=0;x<w;x+=step){
                int i=x/step+1;
                UV b={top[i].x+(bot[i].x-top[i].x)*t,top[i].y+(bot[i].y-top[i].y)*t};
                if(a.x==x && b.x==x+step && a.y==y && b.y==y){
                    std::memcpy(dst+y*w+x,src+y*w+x,step*sizeof(uint32_t));
                    a=b;
                    continue;
                }
                float du=(b.x-a.x)/step,dv=(b.y-a.y)/step;
                // Use fixed point increments on interior spans. Check both
                // ends for a full one-pixel bilinear footprint first.
                if((hood || y<170 || y>325 || x<340 || x>700)
                   && a.x>1 && b.x>1 && a.x<w-2 && b.x<w-2
                   && a.y>1 && b.y>1 && a.y<h-2 && b.y<h-2){
                    int u=int(a.x*65536),v=int(a.y*65536);
                    int dx=int(du*65536),dy=int(dv*65536);
                    for(int j=0;j<step;j++,u+=dx,v+=dy){
                        const uint32_t* s=src+(v>>16)*w+(u>>16);
                        unsigned f=(u>>8)&255;
                        dst[y*w+x+j]=mix(mix(s[0],s[1],f),mix(s[w],s[w+1],f),(v>>8)&255);
                    }
                    a=b;
                    continue;
                }
                for(int j=0;j<step;j++){
                    float u=a.x+du*j,v=a.y+dv*j;
                    dst[y*w+x+j]=(!hood&&u>420&&u<625&&v>211&&v<279)
                       ?eye(src,shut,u,v,pose):tex(src,w,h,u,v);
                }
                a=b;
            }
        }
    }
    return 1;
}
