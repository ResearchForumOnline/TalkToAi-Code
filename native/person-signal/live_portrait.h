// Perspective texture projection for the two call characters. The calibrated
// front view supplies albedo. Neck, clavicles and spine have separate joints.
// All state lives on the caller's clock, no decoder or global mutable state.
namespace live_portrait {
using namespace zero_face;
struct V3 {
    float x,y,z;
    V3 operator+(V3 b)const{return {x+b.x,y+b.y,z+b.z};}
    V3 operator-(V3 b)const{return {x-b.x,y-b.y,z-b.z};}
    V3 operator*(float s)const{return {x*s,y*s,z*s};}
    float dot(V3 b)const{return x*b.x+y*b.y+z*b.z;}
    V3 cross(V3 b)const{return {y*b.z-z*b.y,z*b.x-x*b.z,x*b.y-y*b.x};}
    V3 unit()const{return *this*(1.f/std::sqrt(std::fmax(1e-12f,dot(*this))));}
};
// The foreground arm and the sleeve on the body share this joint chain.
// Units are visible frame heights in the call camera (positive y is up).
struct Sleeve {
    V3 wrist,shoulder,elbow;
    float side,lift=0,dx=0,dy=0,roll=0,fold=0;
    void solve(bool hood,const float* p,float mirror){
        side=-mirror;
        lift=p[0];
        float z=p[3],f=1-z/3.45f;
        wrist={side*p[1]*f,.48f+(p[2]-.48f)*f,z};
        // The collar rolls forward as the wrist reaches out. A high
        // wave shrugs the shoulder more than a gesture near the chest.
        float reach=limit((z-.31f)*2,0,1);
        float high=limit((p[2]+.02f)*2.8f,0,1);
        dx=lift*((p[1]-.34f)*.069f+.010f*high);
        dy=lift*(.009f+.014f*high+.010f*reach);
        shoulder={side*((hood?.353f:.383f)+dx),(hood?.303f:.238f)+dy,.012f+.052f*lift*reach};
        V3 delta=wrist-shoulder;
        float d=std::sqrt(delta.dot(delta));
        V3 chord=delta.unit(), pole={.32f*side,-1.f,.23f};
        V3 down=(pole-chord*pole.dot(chord)).unit();
        const float lower=.56f,upper=.635f;
        float arm=(upper*upper-lower*lower+d*d)/(2*std::fmax(d,.001f));
        elbow=shoulder+chord*arm+down*std::sqrt(std::fmax(.001f,upper*upper-arm*arm));
        // Project the upper sleeve back to the calibrated resting arm.
        float span=side*(elbow.x-shoulder.x);
        roll=lift*limit((span-.161f)*.54f,-.119f,.116f);
        fold=lift*limit((elbow.z-.075f)*.056f,-.011f,.034f);
    }
};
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
    // A rounded shoulder at the tangent of each volume keeps the
    // silhouette continuous as a turn crosses a projection grid line.
    float t=1.f-sq(x/rx)-sq(y/ry);
    constexpr float radius=.52f,width=radius*radius;
    if(t>=width)return std::sqrt(t);
    if(t<=-width)return 0;
    float s=.5f+t*(.5f/width);
    return radius*s*s*(2-s);
}
struct UV { float x,y; };
struct Bust {
    bool hood;
    const float* p;
    Rotation neck,spine;
    float w,h,effort,swing,jaw;
    Sleeve sleeve[2];
    Bust(bool zero,const float* pose,int width,int height,bool dynamics):
        hood(zero),p(pose),neck(p[1],p[0],p[2]),
        spine(p[3],p[4],p[5]),w(float(width)),h(float(height)),
        effort(dynamics?p[14]:0.f),swing(dynamics?p[16]:0.f),jaw(dynamics?p[17]:0.f) {
        if(dynamics)for(int k=0;k<2;k++)
            if(p[18+k*4]>.001f)sleeve[k].solve(hood,p+18+k*4,k?-1.f:1.f);
    }
    UV trace(float u,float v) const {
        // Work in units of frame height. The table and edges of the
        // photographic set are fixed, including when the speaker leans in.
        float x=(u-w*.5f)/h, y=v/h;
        const Sleeve &arm=sleeve[x>0];
        if(arm.lift>.001f){
            float scale=hood?.77f:1.f;
            float lateral=std::fabs(x)/scale;
            float along=y/scale-(1-arm.shoulder.y);
            // Weight the collar, deltoid and upper arm separately. The
            // neckline stays planted while the jacket gathers at the elbow.
            float weight=smooth((lateral-.168f)/.176f)*fall((lateral-.53f)/.18f)
                       *smooth((along+.22f)/.15f)*fall((along-.41f)/.16f);
            float bend=limit(along,0,.42f);
            float turn=arm.roll*bend;
            float tuck=arm.fold*smooth(bend/.32f);
            u-=h*scale*arm.side*weight*(arm.dx+turn+.32f*tuck);
            v+=h*scale*weight*(arm.dy+tuck+arm.roll*(lateral-.38f));
            x=(u-w*.5f)/h; y=v/h;
        }
        float waist=hood?.86f:1.07f, pivot=hood?.376f:.495f;
        float body=fall((std::fabs(x)-.49f)/.18f)*fall((y-waist+.15f)/.15f);
        float top=smooth(y/.055f);
        float lower=smooth((y-.33f)/.34f);
        float head=fall((y-pivot-.02f)/.128f)*fall((std::fabs(x)-.191f)/.101f);
        if(hood)head*=1-.76f*smooth((y-.356f)/.085f)*smooth(1-sq(x/.133f));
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
        float d,drape=0;
        if(hood){
            // A rounded crown sits behind the projecting rim. The outer
            // silhouette must follow a turn as well as the central seam.
            float hoodWidth=.186f+.069f*smooth((y-.06f)/.31f);
            d=.152f*oval(x,y-.225f,hoodWidth,.27f)
              +.061f*oval(x,y-.303f,.221f,.159f);
            // The hanging cowl opens slightly with a syllable. A turn
            // carries its lower folds past the head before they settle.
            drape=smooth(1-sq(x/.262f)-sq((y-.334f)/.139f));
            d+=drape*.022f*effort;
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
        if(hood){
            a-=h*drape*(.34f*swing+.044f*x*effort);
            b-=h*drape*(.009f*effort+.34f*x*swing);
            // Keep the knot at the collar and let the tail lag the torso.
            float tie=smooth((y-.46f)/.28f)*smooth(1-sq(x/.115f));
            a-=h*tie*(.32f*swing+.078f*p[5]);
            b+=h*effort*.004f*smooth(1-sq(x/.157f)-sq((y-.45f)/.105f));
        }else{
            float eye=a<522.f?464.4f:580.4f;
            float ey=a<522.f?246.8f:242.5f;
            float dx=a-eye,dy=b-ey;
            // Brow frontalis, cheek lift and the corners of the lips.
            float raised=p[12]+(a<522.f?-.16f:.16f)*(p[13]+p[12]*.6f);
            b+=raised*smooth(1-sq(dx/53)-sq((dy+31)/24))*7.1f;
            float side=a-532.f;
            float cheek=smooth(1-sq((std::fabs(side)-50)/51)-sq((b-376)/54));
            b+=p[13]*cheek*7.f;
            a-=(side>0?1.f:-1.f)*p[13]*cheek*3.2f;
            // The speech surface moves the lips and mandible. Recruit the
            // masseter and lower eyelid without disturbing the lip seal.
            float muscle=smooth(1-sq((std::fabs(side)-71)/46)-sq((b-357)/71));
            float squint=smooth(1-sq(dx/46)-sq((dy-17)/29));
            b+=squint*limit(p[13],0.f,1.f)*2.8f-jaw*muscle*3.1f;
            a+=(side>0?1.f:-1.f)*jaw*muscle*2.4f;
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
    float blink=limit(p[9],0,1);
    float gaze=limit(p[11],-4.f,4.f);
    // The upper lid follows a vertical gaze more than the lower lid.
    // Project iris displacement inside the aperture, preserving the corners.
    float follow=gaze*(1.f-blink)*lid*(.46f-.27f*smooth((y+8.f)/14.f));
    y-=follow;
    float ball=smooth((1-sq(x/28)-sq(y/13.8f))*1.64f);
    float sx=u-limit(p[10],-6.f,6.f)*ball;
    float sy=v-follow-(gaze-follow)*ball;
    uint32_t base=tex(face,1056,792,sx,sy);
    if(lid<=0)return base;
    // Slide the lids over the intact iris. The leading lid reaches the
    // lash line first. Use the actor's own blink material behind it.
    blink+=blink*(1-blink)*(u<522?.13f:-.13f);
    float arc=limit(1-sq(x/24),0,1);
    float upper=2.4f-(1-blink)*12.3f*arc;
    float lower=2.4f+(1-blink)*6.9f*arc;
    // Occlusion tracks the moving lash line rather than the iris.
    float shade=ball*smooth((upper+9.f-y)/9.f);
    if(shade>0)base=mix(base,0xff241b21u,unsigned(shade*53));
    if(blink<.01f)return base;
    float edge=std::max(upper-y,y-lower);
    float covered=std::max(smooth((edge+1.9f)/3.8f),smooth((blink-.82f)/.17f));
    float opacity=smooth(blink/.30f)*covered*std::min(1.f,2.1f*lid);
    float ly=v-follow+1.2f+(2.4f-upper)*smooth((lower-y)/5)*lid;
    return mix(base,tex(shut,1056,792,u-1.25f,ly),unsigned(opacity*256));
}

// Bounce the two practical lights off the coloured cowl seams, sleeve
// edges and haze. Only existing blue/violet chroma can reflect a light.
// Neutral shirt, tie and the unlit hood opening remain exactly unchanged.
static void rim(uint32_t* dst,int w,int h,float energy){
    if(energy<.005f)return;
    const int gain=int(energy*256);
    for(int y=0;y<h*77/100;y++){
        uint32_t* row=dst+y*w;
        for(int x=w/2-h*3/4;x<w/2+h*3/4;x++){
            uint32_t pixel=row[x];
            int blue=pixel&255,green=(pixel>>8)&255,red=(pixel>>16)&255;
            int chroma=blue-((green+red)>>1);
            if(chroma<=3)continue;
            int light=std::min(220,(chroma*gain)>>7);
            bool violet=x<w/2;
            red+=((255-red)*light*(violet?174:52))>>16;
            green+=((255-green)*light*(violet?73:165))>>16;
            blue+=((255-blue)*light)>>8;
            row[x]=0xff000000u|(red<<16)|(green<<8)|blue;
        }
    }
}
}

static int draw_bust(uint32_t* dst,const uint32_t* src,const uint32_t* shut,
                     int w,int h,int hood,const float* pose,int n,bool dynamics){
    using namespace live_portrait;
    if(!src||!dst||!pose||src==dst||n!=(dynamics?26:14))return 0;
    if(hood ? (w!=1152||h!=648) : (w!=1056||h!=792||!shut))return 0;
    for(int i=0;i<n;i++){
        if(!std::isfinite(pose[i])||std::fabs(pose[i])>(i<9?.29f:9.f))return 0;
    }
    if(dynamics && (pose[14]<0||pose[14]>1||pose[15]<0||pose[15]>1||
                    std::fabs(pose[16])>.12f||pose[17]<0||pose[17]>1))return 0;
    if(dynamics)for(int i=18;i<26;i+=4){
        if(pose[i]<0||pose[i]>1||std::fabs(pose[i+1])>1||std::fabs(pose[i+2])>1||
           pose[i+3]<0||pose[i+3]>.94f)return 0;
    }
    Bust model(hood!=0,pose,w,h,dynamics);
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
                // A stationary head can still blink or change focus. Do not
                // copy individual strips straight across the eye aperture.
                bool clearOfEyes=hood || (a.y<211 && b.y<211) || (a.y>279 && b.y>279) ||
                                 (a.x<420 && b.x<420) || (a.x>625 && b.x>625);
                if(clearOfEyes && a.x==x && b.x==x+step && a.y==y && b.y==y){
                    std::memcpy(dst+y*w+x,src+y*w+x,step*sizeof(uint32_t));
                    a=b;
                    continue;
                }
                float du=(b.x-a.x)/step,dv=(b.y-a.y)/step;
                // Use fixed point increments on interior spans. Check both
                // ends for a full one-pixel bilinear footprint first.
                if(clearOfEyes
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
    if(hood&&dynamics)rim(dst,w,h,pose[15]);
    return 1;
}

EXPORT int zero_live_bust(uint32_t* dst,const uint32_t* src,const uint32_t* shut,
                          int w,int h,int hood,const float* pose,int n){
    return draw_bust(dst,src,shut,w,h,hood,pose,n,false);
}

EXPORT int zero_live_bust_v2(uint32_t* dst,const uint32_t* src,const uint32_t* shut,
                             int w,int h,int hood,const float* pose,int n){
    return draw_bust(dst,src,shut,w,h,hood,pose,n,true);
}
