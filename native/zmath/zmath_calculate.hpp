// Portable integer calculator, C++17. One public entry point at the bottom.
// The inlined arithmetic core was compiled from arithmetic.zm with ZMath Code
// 0.1.9-preview.1. Original compiler support code © 2026 Shafaet Brady Hussain,
// Apache-2.0. See the accompanying ZMath Code LICENSE and NOTICE.
// Modified for embedding: namespace, inline linkage, no CLI or fuel accounting,
// removal of dead labels, and a non-terminating zero-divisor safeguard.
// Rebuild with export.py. Do not edit the generated header by hand.
#pragma once
#include <cstdint>
#include <string>
#include <string_view>

namespace zchip_portable_math {
using zm_int = std::int64_t;
using zm_uint = std::uint64_t;
using view = std::string_view;
constexpr zm_int invalid = INT64_C(1000000000000000000);
static_assert(static_cast<zm_int>(~zm_uint{0}) == -1, "Two's complement target required");

// BEGIN official ZMath emit-c functions, adapted by export.py
inline zm_int divop(zm_int a,zm_int b,int op){
 if(!b)return invalid;
 if(a==INT64_MIN&&b==-1)return op<2?a:0;
 zm_int q=a/b,r=a%b,adjust=r&&((a<0)!=(b<0));
 return op==0?q:op==1?q-adjust:op==2?r:adjust?r+b:r;
}
inline zm_int f0(zm_int r0){
zm_int r1={0};
zm_int r2={0};
zm_int r3={0};
zm_int r4={0};
r1=(zm_int)UINT64_C(0);
r2=r0<r1;
if(!r2)goto L6;
r3=(zm_int)UINT64_C(0);
r4=(zm_int)((zm_uint)r3-(zm_uint)r0);
return r4;
L6:
return r0;
}
inline zm_int f1(zm_int r0){
zm_int r1={0};
zm_int r2={0};
zm_int r3={0};
zm_int r4={0};
zm_int r5={0};
zm_int r6={0};
zm_int r7={0};
r1=(zm_int)UINT64_C(999999999999999999);
r2=(zm_int)(-(zm_uint)r1);
r3=r0<r2;
r4=(zm_int)UINT64_C(1);
if(r3)goto L8;
r5=(zm_int)UINT64_C(999999999999999999);
r6=r0>r5;
r4=!!r6;
L8:
if(!r4)goto L11;
r7=(zm_int)UINT64_C(1000000000000000000);
return r7;
L11:
return r0;
}
inline zm_int f2(zm_int r0,zm_int r1,zm_int r2){
zm_int r3={0};
zm_int r4={0};
zm_int r5={0};
zm_int r6={0};
zm_int r7={0};
zm_int r8={0};
zm_int r9={0};
zm_int r10={0};
zm_int r11={0};
zm_int r12={0};
zm_int r13={0};
zm_int r14={0};
zm_int r15={0};
zm_int r16={0};
zm_int r17={0};
zm_int r18={0};
zm_int r19={0};
zm_int r20={0};
zm_int r21={0};
zm_int r22={0};
zm_int r23={0};
zm_int r24={0};
zm_int r25={0};
zm_int r26={0};
zm_int r27={0};
zm_int r28={0};
zm_int r29={0};
zm_int r30={0};
zm_int r31={0};
zm_int r32={0};
zm_int r33={0};
zm_int r34={0};
zm_int r35={0};
zm_int r36={0};
zm_int r37={0};
zm_int r38={0};
zm_int r39={0};
zm_int r40={0};
zm_int r41={0};
r3=f1(r1);
r4=(zm_int)UINT64_C(1000000000000000000);
r5=r3==r4;
r6=(zm_int)UINT64_C(1);
if(r5)goto L9;
r7=f1(r2);
r8=(zm_int)UINT64_C(1000000000000000000);
r9=r7==r8;
r6=!!r9;
L9:
if(!r6)goto L12;
r10=(zm_int)UINT64_C(1000000000000000000);
return r10;
L12:
r11=(zm_int)UINT64_C(1);
r12=r0==r11;
if(!r12)goto L18;
r13=(zm_int)((zm_uint)r1+(zm_uint)r2);
r14=f1(r13);
return r14;
L18:
r15=(zm_int)UINT64_C(2);
r16=r0==r15;
if(!r16)goto L24;
r17=(zm_int)((zm_uint)r1-(zm_uint)r2);
r18=f1(r17);
return r18;
L24:
r19=(zm_int)UINT64_C(3);
r20=r0==r19;
if(!r20)goto L42;
r21=(zm_int)UINT64_C(0);
r22=r2==r21;
if(!r22)goto L32;
r23=(zm_int)UINT64_C(0);
return r23;
L32:
r24=f0(r1);
r25=(zm_int)UINT64_C(999999999999999999);
r26=f0(r2);
r27=divop(r25,r26,0);
r28=r24>r27;
if(!r28)goto L40;
r29=(zm_int)UINT64_C(1000000000000000000);
return r29;
L40:
r30=(zm_int)((zm_uint)r1*(zm_uint)r2);
return r30;
L42:
r31=(zm_int)UINT64_C(4);
r32=r0==r31;
if(!r32)goto L58;
r33=(zm_int)UINT64_C(0);
r34=r2==r33;
if(!r34)goto L50;
r35=(zm_int)UINT64_C(1000000000000000000);
return r35;
L50:
r36=divop(r1,r2,2);
r37=(zm_int)UINT64_C(0);
r38=r36!=r37;
if(!r38)goto L56;
r39=(zm_int)UINT64_C(1000000000000000000);
return r39;
L56:
r40=divop(r1,r2,0);
return r40;
L58:
r41=(zm_int)UINT64_C(1000000000000000000);
return r41;
}
// END generated core

inline bool digit(char c) noexcept { return c >= '0' && c <= '9'; }
inline bool prefix(view v, view p) noexcept { return v.substr(0,p.size()) == p; }

// Only a canonical integer with one to eighteen decimal digits.
inline zm_int number(view v) noexcept {
    if (v.empty() || v.size() > 18 || (v.size() > 1 && v.front() == '0')) return invalid;
    zm_int x = 0;
    for (char c : v) {
        if (!digit(c)) return invalid;
        x = x * 10 + (c - '0');
    }
    return x;
}

// Fixed resource limits independent of operator precedence and input whitespace.
class Formula {
    view s;
    std::size_t pos = 0;
    unsigned operations = 0;
    unsigned binary = 0;
    char peek() noexcept {
        if (pos < s.size() && s[pos] == ' ') ++pos;
        return pos < s.size() ? s[pos] : '\0';
    }
    zm_int apply(int op, zm_int a, zm_int b) noexcept {
        if (a == invalid || b == invalid || ++operations > 32) return invalid;
        return f2(op,a,b);
    }
    zm_int atom(unsigned depth, bool allow_sign) noexcept {
        const bool negative = allow_sign && peek() == '-';
        if (negative) ++pos;
        zm_int value;
        if (peek() == '(') {
            if (depth >= 8) return invalid;
            ++pos;
            value = sum(depth+1);
            if (value == invalid || peek() != ')') return invalid;
            ++pos;
        } else {
            const auto begin = pos;
            while (pos < s.size() && digit(s[pos])) ++pos;
            value = number(s.substr(begin,pos-begin));
        }
        return negative ? apply(2,0,value) : value;
    }
    zm_int product(unsigned depth, bool allow_sign) noexcept {
        zm_int a = atom(depth,allow_sign);
        while (a != invalid) {
            const char op = peek();
            if (op != '*' && op != '/') break;
            ++pos;
            ++binary;
            const zm_int b = atom(depth,false);
            a = apply(op == '*' ? 3 : 4,a,b);
        }
        return a;
    }
    zm_int sum(unsigned depth) noexcept {
        zm_int a = product(depth,true);
        while (a != invalid) {
            const char op = peek();
            if (op != '+' && op != '-') break;
            ++pos;
            ++binary;
            const zm_int b = product(depth,false);
            a = apply(op == '+' ? 1 : 2,a,b);
        }
        return a;
    }
public:
    explicit Formula(view raw) noexcept : s(raw) {}
    zm_int run() noexcept {
        const zm_int a = sum(0);
        return pos == s.size() && binary != 0 ? a : invalid;
    }
};

// Reject common dates unless the user explicitly asks for a calculation.
inline bool looks_like_date(view v) noexcept {
    const auto p=v.find_first_of("-/");
    if (p==view::npos || p==0 || p>4) return false;
    const auto q=v.find(v[p],p+1);
    if (q==view::npos || q<=p+1 || q>p+3) return false;
    const auto tail=v.size()-q-1;
    if (tail==0 || tail>4 || (p!=4 && tail!=4)) return false;
    for (std::size_t i=0;i<v.size();++i)
        if (i!=p && i!=q && !digit(v[i])) return false;
    return true;
}

inline zm_int words(view s) noexcept {
    struct Rule { view start, connector; int op; bool reverse; };
    static constexpr Rule rules[] = {
        {""," plus ",1,false}, {""," minus ",2,false}, {""," times ",3,false},
        {""," multiplied by ",3,false}, {""," divided by ",4,false},
        {"add "," and ",1,false}, {"add "," to ",1,false},
        {"subtract "," from ",2,true}, {"multiply "," by ",3,false},
        {"divide "," by ",4,false}, {"sum of "," and ",1,false},
        {"product of "," and ",3,false}, {"quotient of "," and ",4,false},
        {"absolute difference between "," and ",2,false}
    };
    if (prefix(s,"the ")) s.remove_prefix(4);
    for (const auto &r : rules) {
        if (!prefix(s,r.start)) continue;
        const view args=s.substr(r.start.size());
        const auto mid=args.find(r.connector);
        if (mid==view::npos) continue;
        const auto x=number(args.substr(0,mid));
        const auto y=number(args.substr(mid+r.connector.size()));
        if (x==invalid || y==invalid) continue;
        const bool invert=r.reverse || (r.start=="absolute difference between " && x<y);
        return invert ? f2(r.op,y,x) : f2(r.op,x,y);
    }
    if (prefix(s,"double ")) return f2(3,number(s.substr(7)),2);
    if (prefix(s,"twice ")) return f2(3,number(s.substr(6)),2);
    if (prefix(s,"triple ")) return f2(3,number(s.substr(7)),3);
    if (prefix(s,"half of ")) return f2(4,number(s.substr(8)),2);
    if (prefix(s,"square of ")) {
        const zm_int x=number(s.substr(10));
        return f2(3,x,x);
    }
    return invalid;
}

inline zm_int parse(const std::string &input) {
    if (input.empty() || input.size()>256) return invalid;
    std::string normalized;
    normalized.reserve(input.size());
    for (unsigned char c : input) {
        if (c<32 || c>126) return invalid;
        if (c==' ' && (normalized.empty() || normalized.back()==' ')) continue;
        normalized.push_back(static_cast<char>(c>='A' && c<='Z' ? c+32 : c));
    }
    view s(normalized);
    if (!s.empty() && s.back()==' ') s.remove_suffix(1);
    if (!s.empty() && s.back()=='?') {
        s.remove_suffix(1);
        if (!s.empty() && s.back()==' ') s.remove_suffix(1);
    }
    bool explicit_math=false;
    static constexpr view preambles[]={"what is ","what's ","how much is ",
        "calculate ","compute ","evaluate ","solve ","please calculate ","please compute "};
    for (auto p : preambles) {
        if (prefix(s,p)) {
            s.remove_prefix(p.size());
            explicit_math=true;
            break;
        }
    }
    if (s.empty() || (!explicit_math && looks_like_date(s))) return invalid;
    for (char c : s) if (c>='a' && c<='z') return words(s);
    return Formula(s).run();
}
} // namespace zchip_portable_math

// True returns a canonical base-10 integer. False clears reply and leaves
// the caller free to take its normal fallback path. No I/O, dynamic code or shell.
inline bool zmath_calculate(const std::string &prompt, std::string &reply) {
    const auto value=zchip_portable_math::parse(prompt);
    if (value==zchip_portable_math::invalid) {
        reply.clear();
        return false;
    }
    reply=std::to_string(value);
    return true;
}
