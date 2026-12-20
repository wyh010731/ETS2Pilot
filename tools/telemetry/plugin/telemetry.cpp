// Minimal read-only ETS2 SDK bridge. No Qt, Python runtime or blocking IO.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include "scssdk_telemetry.h"
#include "eurotrucks2/scssdk_eut2.h"
#include "common/scssdk_telemetry_truck_common_channels.h"
#include "vehicle_parameters.hpp"

namespace {
constexpr char NAME[] = "Local\\ETS2Pilot.Ego.v1";
constexpr char MAGIC[] = "ETS2EGO1";
constexpr uint32_t LIVE = 1, PAUSED = 2;
constexpr uint64_t POSE = 1, SPEED = 2, VELOCITY = 4;
struct alignas(8) Snapshot {
    char magic[8]; uint32_t version; uint32_t size;
    volatile LONG64 sequence;
    uint64_t session;
    uint32_t process_id; uint32_t flags;
    uint64_t frame; uint64_t render_us; uint64_t simulation_us;
    uint64_t paused_simulation_us; uint64_t valid;
    double x,y,z;
    float heading,pitch,roll,speed;
    float vx,vy,vz;
    uint32_t supported;
    uint64_t pose_frame,speed_frame,velocity_frame,time_epoch;
    int32_t gear; float rpm,effective_steering,effective_throttle,effective_brake; uint32_t vehicle_flags;
};
static_assert(sizeof(Snapshot)==192,"Protocol size");
static_assert(offsetof(Snapshot,sequence)==16,"Atomic sequence alignment");
static_assert(offsetof(Snapshot,x)==80,"Pose layout");
static_assert(offsetof(Snapshot,time_epoch)==160,"Clock layout");
HANDLE mapping=nullptr;
Snapshot* shared=nullptr;
Snapshot state{};

bool alive(DWORD pid) {
    HANDLE process=OpenProcess(SYNCHRONIZE,FALSE,pid);
    if(!process) return GetLastError()==ERROR_ACCESS_DENIED;
    const bool result=WaitForSingleObject(process,0)==WAIT_TIMEOUT;
    CloseHandle(process); return result;
}
void publish() {
    if(!shared) return;
    InterlockedIncrement64(&shared->sequence); // odd: write in progress
    MemoryBarrier();
    memcpy(shared->magic,state.magic,16);
    memcpy(reinterpret_cast<char*>(shared)+24,reinterpret_cast<const char*>(&state)+24,sizeof(Snapshot)-24);
    MemoryBarrier();
    InterlockedIncrement64(&shared->sequence); // even: complete snapshot
    vehicle_parameters::publish(state.session,state.frame,state.flags);
}
void release() {
    vehicle_parameters::close();
    if(shared) { UnmapViewOfFile(shared); shared=nullptr; }
    if(mapping) { CloseHandle(mapping); mapping=nullptr; }
}
SCSAPI_VOID frame_start(const scs_event_t,const void* info,const scs_context_t) {
    const auto* frame=static_cast<const scs_telemetry_frame_start_t*>(info);
    ++state.frame;
    vehicle_parameters::begin();
    state.valid&=7; // Vehicle fields are valid only when refreshed this frame.
    if(frame) {
        state.render_us=frame->render_time;
        state.simulation_us=frame->simulation_time;
        state.paused_simulation_us=frame->paused_simulation_time;
        if(frame->flags&SCS_TELEMETRY_FRAME_START_FLAG_timer_restart) {
            ++state.time_epoch; state.valid=0;
        }
    }
}
SCSAPI_VOID frame_end(const scs_event_t,const void*,const scs_context_t) { publish(); }
SCSAPI_VOID mode(const scs_event_t event,const void*,const scs_context_t) {
    if(event==SCS_TELEMETRY_EVENT_paused) state.flags|=PAUSED;
    else state.flags&=~PAUSED;
    publish();
}
SCSAPI_VOID pose(const scs_string_t,const scs_u32_t,const scs_value_t* value,const scs_context_t) {
    if(!value||value->type!=SCS_VALUE_TYPE_dplacement) { state.valid&=~POSE; return; }
    const auto& p=value->value_dplacement;
    state.x=p.position.x; state.y=p.position.y; state.z=p.position.z;
    state.heading=p.orientation.heading; state.pitch=p.orientation.pitch; state.roll=p.orientation.roll;
    state.valid|=POSE; state.pose_frame=state.frame;
}
SCSAPI_VOID speed(const scs_string_t,const scs_u32_t,const scs_value_t* value,const scs_context_t) {
    if(!value||value->type!=SCS_VALUE_TYPE_float) { state.valid&=~SPEED; return; }
    state.speed=value->value_float.value; state.valid|=SPEED; state.speed_frame=state.frame;
}
SCSAPI_VOID velocity(const scs_string_t,const scs_u32_t,const scs_value_t* value,const scs_context_t) {
    if(!value||value->type!=SCS_VALUE_TYPE_fvector) { state.valid&=~VELOCITY; return; }
    state.vx=value->value_fvector.x; state.vy=value->value_fvector.y; state.vz=value->value_fvector.z;
    state.valid|=VELOCITY; state.velocity_frame=state.frame;
}
SCSAPI_VOID vehicle(const scs_string_t,const scs_u32_t,const scs_value_t* value,const scs_context_t context) {
    const uint64_t bit=reinterpret_cast<uintptr_t>(context);
    state.valid&=~bit;
    if(!value) return;
    if(bit==8) { if(value->type!=SCS_VALUE_TYPE_s32) return; state.gear=value->value_s32.value; }
    else if(bit<=128) {
        if(value->type!=SCS_VALUE_TYPE_float) return;
        const float v=value->value_float.value;
        if(bit==16) state.rpm=v;
        else if(bit==32) state.effective_steering=v;
        else if(bit==64) state.effective_throttle=v;
        else state.effective_brake=v;
    } else {
        if(value->type!=SCS_VALUE_TYPE_bool) return;
        const uint32_t flag=bit==256?1:bit==512?2:4;
        if(value->value_bool.value) state.vehicle_flags|=flag; else state.vehicle_flags&=~flag;
    }
    state.valid|=bit;
}

}

extern "C" __declspec(dllexport) SCSAPI_RESULT scs_telemetry_init(const scs_u32_t version,const scs_telemetry_init_params_t* params) {
    if(version!=SCS_TELEMETRY_VERSION_1_01&&version!=SCS_TELEMETRY_VERSION_1_00) return SCS_RESULT_unsupported;
    if(!params||mapping) return SCS_RESULT_invalid_parameter;
    const auto* api=static_cast<const scs_telemetry_init_params_v100_t*>(params);
    if(!api->common.game_id||strcmp(api->common.game_id,SCS_GAME_ID_EUT2)!=0) return SCS_RESULT_unsupported;
    mapping=CreateFileMappingA(INVALID_HANDLE_VALUE,nullptr,PAGE_READWRITE,0,sizeof(Snapshot),NAME);
    if(!mapping) return SCS_RESULT_generic_error;
    const bool existed=GetLastError()==ERROR_ALREADY_EXISTS;
    shared=static_cast<Snapshot*>(MapViewOfFile(mapping,FILE_MAP_ALL_ACCESS,0,0,sizeof(Snapshot)));
    if(!shared) { release(); return SCS_RESULT_generic_error; }
    if(existed&&memcmp(shared->magic,MAGIC,8)==0&&(shared->flags&LIVE)&&alive(shared->process_id)) {
        release(); return SCS_RESULT_already_registered;
    }
    memset(&state,0,sizeof(state));
    memcpy(state.magic,MAGIC,8); state.version=1; state.size=sizeof(Snapshot);
    LARGE_INTEGER counter{}; QueryPerformanceCounter(&counter);
    state.session=static_cast<uint64_t>(counter.QuadPart)^(static_cast<uint64_t>(GetCurrentProcessId())<<32);
    state.process_id=GetCurrentProcessId(); state.flags=LIVE|PAUSED;
    // Existing mappings may survive a crashed producer while readers hold them.
    // Resume at an even sequence, then publish a new session atomically.
    if(shared->sequence&1) InterlockedIncrement64(&shared->sequence);
    publish();
    const bool events=
        api->register_for_event(SCS_TELEMETRY_EVENT_configuration,vehicle_parameters::configuration,nullptr)==SCS_RESULT_ok &&
        api->register_for_event(SCS_TELEMETRY_EVENT_frame_start,frame_start,nullptr)==SCS_RESULT_ok &&
        api->register_for_event(SCS_TELEMETRY_EVENT_frame_end,frame_end,nullptr)==SCS_RESULT_ok &&
        api->register_for_event(SCS_TELEMETRY_EVENT_paused,mode,nullptr)==SCS_RESULT_ok &&
        api->register_for_event(SCS_TELEMETRY_EVENT_started,mode,nullptr)==SCS_RESULT_ok;
    const uint32_t flags=SCS_TELEMETRY_CHANNEL_FLAG_each_frame|SCS_TELEMETRY_CHANNEL_FLAG_no_value;
    api->register_for_channel(SCS_TELEMETRY_TRUCK_CHANNEL_local_angular_velocity,SCS_U32_NIL,SCS_VALUE_TYPE_fvector,flags,vehicle_parameters::angular,nullptr);
    for(unsigned i=0;i<32;++i)api->register_for_channel(SCS_TELEMETRY_TRUCK_CHANNEL_wheel_steering,i,SCS_VALUE_TYPE_float,flags,vehicle_parameters::steering,nullptr);
    if(!events||api->register_for_channel(SCS_TELEMETRY_TRUCK_CHANNEL_world_placement,SCS_U32_NIL,SCS_VALUE_TYPE_dplacement,flags,pose,nullptr)!=SCS_RESULT_ok) {
        state.flags=0; publish(); release(); return SCS_RESULT_generic_error;
    }
    state.supported=static_cast<uint32_t>(POSE);
    if(api->register_for_channel(SCS_TELEMETRY_TRUCK_CHANNEL_speed,SCS_U32_NIL,SCS_VALUE_TYPE_float,flags,speed,nullptr)==SCS_RESULT_ok) state.supported|=static_cast<uint32_t>(SPEED);
    if(api->register_for_channel(SCS_TELEMETRY_TRUCK_CHANNEL_local_linear_velocity,SCS_U32_NIL,SCS_VALUE_TYPE_fvector,flags,velocity,nullptr)==SCS_RESULT_ok) state.supported|=static_cast<uint32_t>(VELOCITY);
    const char* names[]={SCS_TELEMETRY_TRUCK_CHANNEL_engine_gear,SCS_TELEMETRY_TRUCK_CHANNEL_engine_rpm,
        SCS_TELEMETRY_TRUCK_CHANNEL_effective_steering,SCS_TELEMETRY_TRUCK_CHANNEL_effective_throttle,
        SCS_TELEMETRY_TRUCK_CHANNEL_effective_brake,SCS_TELEMETRY_TRUCK_CHANNEL_engine_enabled,
        SCS_TELEMETRY_TRUCK_CHANNEL_parking_brake,SCS_TELEMETRY_TRUCK_CHANNEL_electric_enabled};
    for(unsigned i=0;i<8;++i) {
        const uint32_t bit=8u<<i;
        const scs_value_type_t type=i==0?SCS_VALUE_TYPE_s32:i<5?SCS_VALUE_TYPE_float:SCS_VALUE_TYPE_bool;
        if(api->register_for_channel(names[i],SCS_U32_NIL,type,flags,vehicle,reinterpret_cast<scs_context_t>(static_cast<uintptr_t>(bit)))==SCS_RESULT_ok) state.supported|=bit;
    }
    publish();
    if(api->common.log) api->common.log(SCS_LOG_TYPE_message,"ETS2Pilot Ego telemetry v1 initialized (read-only)");
    return SCS_RESULT_ok;
}
extern "C" __declspec(dllexport) SCSAPI_VOID scs_telemetry_shutdown() {
    state.flags=0; state.valid=0; publish(); release();
}
