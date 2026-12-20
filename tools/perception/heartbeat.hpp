#pragma once
#include <windows.h>
#include <cstdint>
#include <cstring>
namespace perception_health {
struct Snapshot {
    char magic[8]; uint32_t version, size;
    volatile LONG64 sequence; uint64_t tick, frame;
    uint32_t pid, live;
};
static_assert(sizeof(Snapshot)==48);
inline HANDLE mapping=nullptr;
inline Snapshot* data=nullptr;
inline void begin() {
    if(!data) {
        mapping=CreateFileMappingW(INVALID_HANDLE_VALUE,nullptr,PAGE_READWRITE,0,48,L"Local\\ETS2Pilot.Perception.v1");
        if(!mapping) return;
        data=static_cast<Snapshot*>(MapViewOfFile(mapping,FILE_MAP_ALL_ACCESS,0,0,48));
        if(!data) { CloseHandle(mapping); mapping=nullptr; return; }
        memset(data,0,48); memcpy(data->magic,"ETS2PER1",8);
        data->version=1; data->size=48; data->pid=GetCurrentProcessId();
    }
    InterlockedIncrement64(&data->sequence); MemoryBarrier();
}
inline void end() {
    if(!data) return;
    data->tick=GetTickCount64(); ++data->frame; data->live=1;
    MemoryBarrier(); InterlockedIncrement64(&data->sequence);
}
inline void close() {
    if(data) {
        InterlockedIncrement64(&data->sequence); data->live=0;
        MemoryBarrier(); InterlockedIncrement64(&data->sequence);
        UnmapViewOfFile(data); data=nullptr;
    }
    if(mapping) { CloseHandle(mapping); mapping=nullptr; }
}
}
