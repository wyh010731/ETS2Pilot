// Input SDK bridge, independently implemented from the official SDK contracts.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <math.h>
#include "scssdk_input.h"
#include "eurotrucks2/scssdk_eut2.h"

namespace {
constexpr char MEMORY[]="Local\\ETS2Pilot.Control.v1";
constexpr char LOCK[]="Local\\ETS2Pilot.Control.Packet.v1";
struct alignas(8) Command {
    char magic[8]; uint32_t version,size;
    uint64_t sequence,writer_session,ego_session,time_epoch,deadline_ms;
    uint32_t pid,enabled;
    float steering,throttle,brake; uint32_t padding;
    uint64_t reserved[2];
};
static_assert(sizeof(Command)==96,"Command layout");
static_assert(offsetof(Command,steering)==64,"Axis layout");
struct alignas(8) Feedback {
    char magic[8]; uint32_t version,size; volatile LONG64 sequence;
    uint64_t tick; uint32_t pid,active;
    uint64_t frames,command_sequence,writer_session;
    uint32_t reason,enabled; float steering,throttle,brake; uint32_t padding;
    uint64_t reserved;
};
static_assert(sizeof(Feedback)==96,"Feedback layout");
HANDLE feedback_mapping=nullptr;
Feedback* feedback=nullptr;
Feedback report{};
void publish_feedback(uint32_t reason) {
    if(!feedback) return;
    report.tick=GetTickCount64(); report.reason=reason;
    InterlockedIncrement64(&feedback->sequence); MemoryBarrier();
    memcpy(feedback->magic,report.magic,16);
    memcpy(reinterpret_cast<char*>(feedback)+24,reinterpret_cast<const char*>(&report)+24,72);
    MemoryBarrier(); InterlockedIncrement64(&feedback->sequence);
}
HANDLE mapping=nullptr,packet_lock=nullptr,bridge_lock=nullptr,ego_mapping=nullptr;
Command* shared=nullptr;
const char* ego=nullptr;
uint64_t frame_seen=0,session_seen=0,epoch_seen=0,last_frame_tick=0,blocked_sequence=0,blocked_writer=0;
unsigned input_index=0;
float axes[3]{};
bool actions[5]{};
bool active=false,activation_pending=false;
const scs_input_device_input_t inputs[]={
    {"steering","ETS2Pilot steering",SCS_VALUE_TYPE_float,0},
    {"aforward","ETS2Pilot throttle",SCS_VALUE_TYPE_float,0},
    {"abackward","ETS2Pilot brake",SCS_VALUE_TYPE_float,0},
    {"ignitionon","ETS2Pilot power",SCS_VALUE_TYPE_bool,0},
    {"ignitionstrt","ETS2Pilot starter",SCS_VALUE_TYPE_bool,0},
    {"parkingbrake","ETS2Pilot parking brake",SCS_VALUE_TYPE_bool,0},
    {"geardrive","ETS2Pilot drive gear",SCS_VALUE_TYPE_bool,0},
    {"gear0","ETS2Pilot neutral gear",SCS_VALUE_TYPE_bool,0}
};
template<class T> T field(const char* bytes,size_t offset) { T value; memcpy(&value,bytes+offset,sizeof(value)); return value; }
void disconnect_ego() {
    if(ego) UnmapViewOfFile(ego);
    if(ego_mapping) CloseHandle(ego_mapping);
    ego=nullptr; ego_mapping=nullptr; last_frame_tick=0;
    frame_seen=session_seen=epoch_seen=0;
}
void cleanup() {
    disconnect_ego();
    report.active=0; report.steering=report.throttle=report.brake=0; publish_feedback(9);
    if(feedback) UnmapViewOfFile(feedback);
    if(feedback_mapping) CloseHandle(feedback_mapping);
    feedback=nullptr; feedback_mapping=nullptr;
    if(shared) UnmapViewOfFile(shared);
    if(mapping) CloseHandle(mapping);
    if(packet_lock) CloseHandle(packet_lock);
    if(bridge_lock) { ReleaseMutex(bridge_lock); CloseHandle(bridge_lock); }
    shared=nullptr; mapping=packet_lock=bridge_lock=nullptr; active=false;
}
bool ego_ready(const Command& c,uint64_t now) {
    if(!ego) {
        ego_mapping=OpenFileMappingA(FILE_MAP_READ,FALSE,"Local\\ETS2Pilot.Ego.v1");
        if(!ego_mapping) return false;
        ego=static_cast<const char*>(MapViewOfFile(ego_mapping,FILE_MAP_READ,0,0,192));
        if(!ego) { disconnect_ego(); return false; }
    }
    char copy[192];
    const auto* sequence=reinterpret_cast<const volatile LONG64*>(ego+16);
    const LONG64 first=*sequence;
    if(first&1) return false;
    MemoryBarrier(); memcpy(copy,ego,sizeof(copy)); MemoryBarrier();
    if(*sequence!=first||field<uint64_t>(copy,16)!=static_cast<uint64_t>(first)) return false;
    if(memcmp(copy,"ETS2EGO1",8)||field<uint32_t>(copy,8)!=1||field<uint32_t>(copy,12)!=192) return false;
    const uint32_t flags=field<uint32_t>(copy,36);
    if(!(flags&1)) { disconnect_ego(); return false; }
    const uint64_t session=field<uint64_t>(copy,24),epoch=field<uint64_t>(copy,160),frame=field<uint64_t>(copy,40);
    if(session!=session_seen||epoch!=epoch_seen) {
        session_seen=session; epoch_seen=epoch; frame_seen=frame; last_frame_tick=0;
    } else if(frame!=frame_seen) { frame_seen=frame; last_frame_tick=now; }
    const uint64_t pose_frame=field<uint64_t>(copy,136);
    return !(flags&2) && (field<uint64_t>(copy,72)&1) && frame>=pose_frame && frame-pose_frame<=1
        && last_frame_tick && now-last_frame_tick<=250 && session==c.ego_session && epoch==c.time_epoch;
}
uint32_t sample() {
    memset(actions,0,sizeof(actions)); report.reserved=0;
    axes[0]=axes[1]=axes[2]=0.f;
    Command c{};
    const DWORD result=WaitForSingleObject(packet_lock,0);
    if(result!=WAIT_OBJECT_0&&result!=WAIT_ABANDONED) return 7;
    memcpy(&c,shared,sizeof(c)); ReleaseMutex(packet_lock);
    report.command_sequence=c.sequence; report.writer_session=c.writer_session; report.enabled=c.enabled;
    const uint64_t now=GetTickCount64();
    const bool ready=ego_ready(c,now);
    if(activation_pending) {
        blocked_sequence=c.sequence; blocked_writer=c.writer_session; activation_pending=false; return 5;
    }
    if(!active||!ready) { blocked_sequence=c.sequence; blocked_writer=c.writer_session; return active?4:8; }
    if(memcmp(c.magic,"ETS2CTL1",8)||c.version!=1||c.size!=sizeof(c)||!c.writer_session||!c.pid
       ||!c.sequence||(c.sequence&1)) return 1;
    if(c.enabled!=1) return 2;
    if(c.deadline_ms<=now||c.deadline_ms-now>250) return 3;
    if(blocked_writer==c.writer_session&&c.sequence<=blocked_sequence) return 5;
    if(!isfinite(c.steering)||!isfinite(c.throttle)||!isfinite(c.brake)
       ||c.steering < -1.f||c.steering>1.f||c.throttle<0.f||c.throttle>1.f||c.brake<0.f||c.brake>1.f
       ||(c.throttle>0.f&&c.brake>0.f)) return 6;
    if(c.reserved[0]&~31ULL || c.reserved[1]>1) return 6;
    for(unsigned i=0;i<5;++i) actions[i]=(c.reserved[0]&(1ULL<<i))!=0;
    DWORD foreground_pid=0; GetWindowThreadProcessId(GetForegroundWindow(),&foreground_pid);
    report.reserved=c.reserved[0]|(static_cast<uint64_t>(foreground_pid)<<32);
    axes[0]=c.steering; axes[1]=c.throttle; axes[2]=c.brake;
    return 0;
}
SCSAPI_VOID activation(const scs_u8_t value,const scs_context_t) {
    active=value!=0;
    report.active=active;
    activation_pending=true;
    // Require a newly published command after focus/device reactivation.
    blocked_sequence=UINT64_MAX; blocked_writer=0;
    if(shared) {
        const DWORD result=WaitForSingleObject(packet_lock,0);
        if(result==WAIT_OBJECT_0||result==WAIT_ABANDONED) {
            blocked_sequence=shared->sequence; blocked_writer=shared->writer_session;
            ReleaseMutex(packet_lock);
            activation_pending=false;
        }
    }
    axes[0]=axes[1]=axes[2]=0.f;
}
SCSAPI_RESULT next(scs_input_event_t* event,const scs_u32_t flags,const scs_context_t) {
    // The SDK flag is authoritative even when no initial active callback occurred.
    if(flags&SCS_INPUT_EVENT_CALLBACK_FLAG_first_after_activation) activation(1,nullptr);
    if(flags&SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame) {
        input_index=0; ++report.frames;
        const uint32_t reason=sample();
        report.active=active; report.steering=axes[0]; report.throttle=axes[1]; report.brake=axes[2];
        publish_feedback(reason);
    }
    if(input_index>=8) return SCS_RESULT_not_found;
    event->input_index=input_index;
    if(input_index<3) event->value_float.value=axes[input_index];
    else event->value_bool.value=actions[input_index-3];
    ++input_index;
    return SCS_RESULT_ok;
}
}
extern "C" __declspec(dllexport) SCSAPI_RESULT scs_input_init(const scs_u32_t version,const scs_input_init_params_t* params) {
    if(version!=SCS_INPUT_VERSION_1_00) return SCS_RESULT_unsupported;
    if(!params||mapping) return SCS_RESULT_invalid_parameter;
    const auto* api=static_cast<const scs_input_init_params_v100_t*>(params);
    if(!api->common.game_id||strcmp(api->common.game_id,SCS_GAME_ID_EUT2)||!api->register_device) return SCS_RESULT_unsupported;
    bridge_lock=CreateMutexA(nullptr,FALSE,"Local\\ETS2Pilot.Control.Bridge.v1");
    if(!bridge_lock) return SCS_RESULT_generic_error;
    const DWORD acquired=WaitForSingleObject(bridge_lock,0);
    if(acquired!=WAIT_OBJECT_0&&acquired!=WAIT_ABANDONED) { CloseHandle(bridge_lock); bridge_lock=nullptr; return SCS_RESULT_already_registered; }
    packet_lock=CreateMutexA(nullptr,FALSE,LOCK);
    mapping=CreateFileMappingA(INVALID_HANDLE_VALUE,nullptr,PAGE_READWRITE,0,sizeof(Command),MEMORY);
    if(!mapping||!packet_lock) { cleanup(); return SCS_RESULT_generic_error; }
    shared=static_cast<Command*>(MapViewOfFile(mapping,FILE_MAP_ALL_ACCESS,0,0,sizeof(Command)));
    if(!shared) { cleanup(); return SCS_RESULT_generic_error; }
    feedback_mapping=CreateFileMappingA(INVALID_HANDLE_VALUE,nullptr,PAGE_READWRITE,0,sizeof(Feedback),"Local\\ETS2Pilot.Control.Status.v1");
    if(!feedback_mapping) { cleanup(); return SCS_RESULT_generic_error; }
    feedback=static_cast<Feedback*>(MapViewOfFile(feedback_mapping,FILE_MAP_ALL_ACCESS,0,0,sizeof(Feedback)));
    if(!feedback) { cleanup(); return SCS_RESULT_generic_error; }
    memset(&report,0,sizeof(report)); memcpy(report.magic,"ETS2ACK1",8);
    report.version=1; report.size=sizeof(report); report.pid=GetCurrentProcessId();
    if(feedback->sequence&1) InterlockedIncrement64(&feedback->sequence);
    publish_feedback(8);
    input_index=0; active=false; activation_pending=false; blocked_sequence=blocked_writer=0;
    scs_input_device_t device{};
    device.name="ets2pilot"; device.display_name="ETS2Pilot Control";
    device.type=SCS_INPUT_DEVICE_TYPE_semantical; device.input_count=8; device.inputs=inputs;
    device.input_active_callback=activation; device.input_event_callback=next;
    if(api->register_device(&device)!=SCS_RESULT_ok) { cleanup(); return SCS_RESULT_generic_error; }
    if(api->common.log) api->common.log(SCS_LOG_TYPE_message,"ETS2Pilot Control v1 initialized (inactive until commanded)");
    return SCS_RESULT_ok;
}
extern "C" __declspec(dllexport) SCSAPI_VOID scs_input_shutdown() { cleanup(); }

