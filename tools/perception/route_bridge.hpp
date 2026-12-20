#pragma once
#include <windows.h>
#include <cstdint>
#include <cstring>
namespace route_bridge {
inline HANDLE handle=nullptr;
inline char* memory=nullptr;
inline void publish(const void* tasks,uint32_t count) {
    if(!memory) {
        handle=CreateFileMappingW(INVALID_HANDLE_VALUE,nullptr,PAGE_READWRITE,0,96032,L"Local\\ETS2Pilot.Route.v1");
        if(!handle)return;
        memory=static_cast<char*>(MapViewOfFile(handle,FILE_MAP_ALL_ACCESS,0,0,96032));
        if(!memory){CloseHandle(handle);handle=nullptr;return;}
    }
    memcpy(memory,"ETS2RTE1",8);
    uint32_t version=1,pid=GetCurrentProcessId();uint64_t tick=GetTickCount64();
    memcpy(memory+8,&version,4);memcpy(memory+12,&count,4);
    memcpy(memory+16,&tick,8);memcpy(memory+24,&pid,4);
    memset(memory+28,0,4);memcpy(memory+32,tasks,96000);
}
inline void close(){if(memory){UnmapViewOfFile(memory);memory=nullptr;}if(handle){CloseHandle(handle);handle=nullptr;}}
}
