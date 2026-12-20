#pragma once
#include "common/scssdk_telemetry_common_configs.h"
namespace vehicle_parameters {
struct Wheel {float x,y,z,radius,angle;uint32_t flags,valid,reserved;};
struct Packet {
    char magic[8];uint32_t version,size;volatile LONG64 sequence;uint64_t session;
    uint32_t pid,flags;uint64_t frame;uint32_t count,valid;float wx,wy,wz;uint32_t reserved;
    Wheel wheels[32];
};
static_assert(sizeof(Packet)==1096,"Vehicle parameters ABI");
inline Packet state{};inline Packet* shared=nullptr;inline HANDLE mapping=nullptr;
inline void publish(uint64_t session,uint64_t frame,uint32_t flags) {
    if(!shared){
        mapping=CreateFileMappingW(INVALID_HANDLE_VALUE,nullptr,PAGE_READWRITE,0,sizeof(Packet),L"Local\\ETS2Pilot.Vehicle.v1");
        if(!mapping)return;
        shared=static_cast<Packet*>(MapViewOfFile(mapping,FILE_MAP_ALL_ACCESS,0,0,sizeof(Packet)));
        if(!shared){CloseHandle(mapping);mapping=nullptr;return;}
        if(shared->sequence&1)InterlockedIncrement64(&shared->sequence);
    }
    memcpy(state.magic,"ETS2VEH1",8);state.version=1;state.size=sizeof(Packet);
    state.session=session;state.frame=frame;state.pid=GetCurrentProcessId();state.flags=flags;
    InterlockedIncrement64(&shared->sequence);MemoryBarrier();
    memcpy(shared,&state,16);memcpy(reinterpret_cast<char*>(shared)+24,reinterpret_cast<char*>(&state)+24,sizeof(Packet)-24);
    MemoryBarrier();InterlockedIncrement64(&shared->sequence);
}
inline void begin(){state.valid=0;for(auto& wheel:state.wheels)wheel.valid&=~16u;}
SCSAPI_VOID angular(const scs_string_t,const scs_u32_t,const scs_value_t* v,const scs_context_t){
    if(v&&v->type==SCS_VALUE_TYPE_fvector){state.wx=v->value_fvector.x;state.wy=v->value_fvector.y;state.wz=v->value_fvector.z;state.valid|=1;}
}
SCSAPI_VOID steering(const scs_string_t,const scs_u32_t index,const scs_value_t* v,const scs_context_t){
    if(index<32&&v&&v->type==SCS_VALUE_TYPE_float){state.wheels[index].angle=v->value_float.value;state.wheels[index].valid|=16;}
}
SCSAPI_VOID configuration(const scs_event_t,const void* info,const scs_context_t){
    auto* config=static_cast<const scs_telemetry_configuration_t*>(info);
    if(!config||!config->id||strcmp(config->id,"truck")||!config->attributes)return;
    state.count=0;memset(state.wheels,0,sizeof(state.wheels));
    for(auto* a=config->attributes;a->name;++a){
        const auto& v=a->value;
        if(!strcmp(a->name,"wheels.count")&&v.type==SCS_VALUE_TYPE_u32)state.count=v.value_u32.value<=32?v.value_u32.value:0;
        if(a->index>=32)continue;
        auto& w=state.wheels[a->index];
        if(!strcmp(a->name,"wheel.position")&&v.type==SCS_VALUE_TYPE_fvector){w.x=v.value_fvector.x;w.y=v.value_fvector.y;w.z=v.value_fvector.z;w.valid|=1;}
        if(!strcmp(a->name,"wheel.radius")&&v.type==SCS_VALUE_TYPE_float){w.radius=v.value_float.value;w.valid|=2;}
        if(!strcmp(a->name,"wheel.steerable")&&v.type==SCS_VALUE_TYPE_bool){if(v.value_bool.value)w.flags|=1;w.valid|=4;}
        if(!strcmp(a->name,"wheel.simulated")&&v.type==SCS_VALUE_TYPE_bool){if(v.value_bool.value)w.flags|=2;w.valid|=8;}
    }
}
inline void close(){if(shared){UnmapViewOfFile(shared);shared=nullptr;}if(mapping){CloseHandle(mapping);mapping=nullptr;}}
}
