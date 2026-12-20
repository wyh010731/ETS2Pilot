#include <windows.h>
#include <shlobj.h>
#include <string>
#include <vector>
#include <d3d11_1.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <cstdint>
#include <cstring>
#include "MinHook.h"
#include "scssdk_telemetry.h"
using Microsoft::WRL::ComPtr;
namespace {
constexpr size_t capacity=1920ull*2160*4;
struct Header {char magic[8];uint32_t version,size;volatile LONG64 sequence;uint64_t tick;uint32_t pid,width,height,stride,format,status;volatile LONG64 lease;};
static_assert(sizeof(Header)==64);
bool displayConfigured=false;
std::string readConfig(const std::wstring& path){
 HANDLE f=CreateFileW(path.c_str(),GENERIC_READ,FILE_SHARE_READ|FILE_SHARE_WRITE,nullptr,OPEN_EXISTING,0,nullptr);
 if(f==INVALID_HANDLE_VALUE)return {};
 DWORD size=GetFileSize(f,nullptr),done=0;std::string data;
 if(size<1024*1024){data.resize(size);if(!ReadFile(f,data.data(),size,&done,nullptr))data.clear();else data.resize(done);}
 CloseHandle(f);return data;
}
bool configured(){
 wchar_t docs[MAX_PATH]{};if(FAILED(SHGetFolderPathW(nullptr,CSIDL_PERSONAL,nullptr,SHGFP_TYPE_CURRENT,docs)))return false;
 std::wstring home=std::wstring(docs)+L"\\Euro Truck Simulator 2\\";
 auto config=readConfig(home+L"config.cfg"),views=readConfig(home+L"multimon_config.sii");
 return config.find("uset r_multimon_mode \"4\"")!=std::string::npos && views.find("pilot_main")!=std::string::npos && views.find("pilot_probe")!=std::string::npos;
}
Header* memory=nullptr;HANDLE mapping=nullptr,worker=nullptr;volatile LONG stopping=0;
SRWLOCK lock=SRWLOCK_INIT;
using Present=HRESULT(STDMETHODCALLTYPE*)(IDXGISwapChain*,UINT,UINT);
Present original=nullptr;void* target=nullptr;
ComPtr<ID3D11Texture2D> source,staging;
ComPtr<ID3D11ShaderResourceView> view;
ComPtr<ID3D11VertexShader> vs;ComPtr<ID3D11PixelShader> ps;ComPtr<ID3D11SamplerState> sampler;
ComPtr<ID3DDeviceContextState> clean;
UINT oldW=0,oldH=0;DXGI_FORMAT oldFormat=DXGI_FORMAT_UNKNOWN;bool pending=false;uint64_t lastCopy=0;
void reset(){source.Reset();staging.Reset();view.Reset();vs.Reset();ps.Reset();sampler.Reset();clean.Reset();oldW=oldH=0;pending=false;}
bool setup(ID3D11Device* device,const D3D11_TEXTURE2D_DESC& input){
 reset();D3D11_TEXTURE2D_DESC d=input;d.BindFlags=D3D11_BIND_SHADER_RESOURCE;d.MiscFlags=0;d.Usage=D3D11_USAGE_DEFAULT;d.CPUAccessFlags=0;
 if(FAILED(device->CreateTexture2D(&d,nullptr,&source))||FAILED(device->CreateShaderResourceView(source.Get(),nullptr,&view)))return false;
 d.Width/=2;d.BindFlags=0;d.Usage=D3D11_USAGE_STAGING;d.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
 if(FAILED(device->CreateTexture2D(&d,nullptr,&staging)))return false;
 const char shader[]=R"(Texture2D image:register(t0);SamplerState samp:register(s0);
 struct V{float4 pos:SV_Position;float2 uv:TEXCOORD;};
 V vertex(uint id:SV_VertexID){V o;float2 p=float2((id<<1)&2,id&2);o.pos=float4(p*float2(2,-2)+float2(-1,1),0,1);o.uv=p;return o;}
 float4 pixel(V i):SV_Target{return image.Sample(samp,float2(i.uv.x*.5,i.uv.y));})";
 ComPtr<ID3DBlob> v,p,error;
 if(FAILED(D3DCompile(shader,sizeof(shader)-1,nullptr,nullptr,nullptr,"vertex","vs_5_0",0,0,&v,&error))||FAILED(D3DCompile(shader,sizeof(shader)-1,nullptr,nullptr,nullptr,"pixel","ps_5_0",0,0,&p,&error)))return false;
 if(FAILED(device->CreateVertexShader(v->GetBufferPointer(),v->GetBufferSize(),nullptr,&vs))||FAILED(device->CreatePixelShader(p->GetBufferPointer(),p->GetBufferSize(),nullptr,&ps)))return false;
 D3D11_SAMPLER_DESC sd{};sd.Filter=D3D11_FILTER_MIN_MAG_MIP_LINEAR;sd.AddressU=sd.AddressV=sd.AddressW=D3D11_TEXTURE_ADDRESS_CLAMP;sd.MaxLOD=D3D11_FLOAT32_MAX;
 if(FAILED(device->CreateSamplerState(&sd,&sampler)))return false;
 ComPtr<ID3D11Device1> d1;if(FAILED(device->QueryInterface(IID_PPV_ARGS(&d1))))return false;
 D3D_FEATURE_LEVEL levels[]={device->GetFeatureLevel()},selected;
 if(FAILED(d1->CreateDeviceContextState(0,levels,1,D3D11_SDK_VERSION,__uuidof(ID3D11Device),&selected,&clean)))return false;
 oldW=input.Width;oldH=input.Height;oldFormat=input.Format;return true;
}
void process(IDXGISwapChain* chain){
 if(!memory)return;
 const uint64_t now=GetTickCount64();const uint64_t lease=InterlockedCompareExchange64(&memory->lease,0,0);
 const bool capture=lease>now&&lease-now<=1000;
 if(!capture&&!displayConfigured){memory->status=1;reset();return;}
 DXGI_SWAP_CHAIN_DESC swap{};if(FAILED(chain->GetDesc(&swap)))return;
 wchar_t name[64]{};GetClassNameW(swap.OutputWindow,name,64);if(wcscmp(name,L"prism3d"))return;
 ComPtr<ID3D11Texture2D> back;if(FAILED(chain->GetBuffer(0,IID_PPV_ARGS(&back))))return;
 D3D11_TEXTURE2D_DESC d{};back->GetDesc(&d);
 if(d.Width%2||d.SampleDesc.Count!=1||d.Width/2ull*d.Height*4>capacity||
 (d.Format!=DXGI_FORMAT_R8G8B8A8_UNORM&&d.Format!=DXGI_FORMAT_B8G8R8A8_UNORM)){memory->status=3;return;}
 ComPtr<ID3D11Device> device;back->GetDevice(&device);
 ComPtr<ID3D11DeviceContext> context;device->GetImmediateContext(&context);
 ComPtr<ID3D11DeviceContext1> c1;if(FAILED(context.As(&c1))){memory->status=4;return;}
 if(!source||oldW!=d.Width||oldH!=d.Height||oldFormat!=d.Format)if(!setup(device.Get(),d)){memory->status=4;return;}
 // Prepare all potentially failing resources before touching the screen.
 ComPtr<ID3D11RenderTargetView> output;if(FAILED(device->CreateRenderTargetView(back.Get(),nullptr,&output))){memory->status=4;return;}
 ComPtr<ID3DDeviceContextState> saved;c1->SwapDeviceContextState(clean.Get(),&saved);
 context->CopyResource(source.Get(),back.Get());
 if(!capture)pending=false;
 if(capture&&pending){D3D11_MAPPED_SUBRESOURCE mapped{};HRESULT hr=context->Map(staging.Get(),0,D3D11_MAP_READ,D3D11_MAP_FLAG_DO_NOT_WAIT,&mapped);
 if(SUCCEEDED(hr)){InterlockedIncrement64(&memory->sequence);MemoryBarrier();
 memory->width=d.Width/2;memory->height=d.Height;memory->stride=d.Width/2*4;memory->format=d.Format;memory->tick=now;
 for(UINT y=0;y<d.Height;++y)memcpy((char*)memory+64+y*memory->stride,(char*)mapped.pData+y*mapped.RowPitch,memory->stride);
 MemoryBarrier();InterlockedIncrement64(&memory->sequence);context->Unmap(staging.Get(),0);pending=false;}}
 if(capture&&!pending&&now-lastCopy>=66){D3D11_BOX box{d.Width/2,0,0,d.Width,d.Height,1};context->CopySubresourceRegion(staging.Get(),0,0,0,0,source.Get(),0,&box);pending=true;lastCopy=now;}
 D3D11_VIEWPORT vp{0,0,(float)d.Width,(float)d.Height,0,1};context->RSSetViewports(1,&vp);
 ID3D11RenderTargetView* rt=output.Get();context->OMSetRenderTargets(1,&rt,nullptr);
 context->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
 context->VSSetShader(vs.Get(),nullptr,0);context->PSSetShader(ps.Get(),nullptr,0);
 ID3D11ShaderResourceView* sr=view.Get();ID3D11SamplerState* sm=sampler.Get();
 context->PSSetShaderResources(0,1,&sr);context->PSSetSamplers(0,1,&sm);context->Draw(3,0);
 context->ClearState();c1->SwapDeviceContextState(saved.Get(),nullptr);memory->status=capture?2:6;
}
HRESULT STDMETHODCALLTYPE present(IDXGISwapChain* chain,UINT interval,UINT flags){
 if(!(flags&DXGI_PRESENT_TEST)&&!stopping){AcquireSRWLockExclusive(&lock);process(chain);ReleaseSRWLockExclusive(&lock);}
 return original(chain,interval,flags);
}
DWORD WINAPI initialize(void*){
 HWND window=CreateWindowExW(0,L"STATIC",L"ETS2Pilot render probe",WS_POPUP,0,0,8,8,nullptr,nullptr,GetModuleHandleW(nullptr),nullptr);
 if(!window)return 0;
 DXGI_SWAP_CHAIN_DESC desc{};desc.BufferCount=1;desc.BufferDesc.Format=DXGI_FORMAT_R8G8B8A8_UNORM;desc.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;desc.OutputWindow=window;desc.SampleDesc.Count=1;desc.Windowed=TRUE;
 ComPtr<IDXGISwapChain> chain;ComPtr<ID3D11Device> device;ComPtr<ID3D11DeviceContext> context;
 HRESULT hr=D3D11CreateDeviceAndSwapChain(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,0,nullptr,0,D3D11_SDK_VERSION,&desc,&chain,&device,nullptr,&context);
 if(SUCCEEDED(hr)&&!stopping){target=(*(void***)chain.Get())[8];
 if(MH_Initialize()==MH_OK&&MH_CreateHook(target,(void*)&present,(void**)&original)==MH_OK&&MH_EnableHook(target)==MH_OK)memory->status=1;else memory->status=5;}
 else if(memory)memory->status=5;
 chain.Reset();context.Reset();device.Reset();DestroyWindow(window);return 0;
}
}
extern "C" __declspec(dllexport) SCSAPI_RESULT scs_telemetry_init(scs_u32_t version,const scs_telemetry_init_params_t*){
 if(version!=SCS_TELEMETRY_VERSION_1_01)return SCS_RESULT_unsupported;
 HMODULE pinned=nullptr;GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS|GET_MODULE_HANDLE_EX_FLAG_PIN,(LPCWSTR)&present,&pinned);
 mapping=CreateFileMappingW(INVALID_HANDLE_VALUE,nullptr,PAGE_READWRITE,0,(DWORD)(capacity+64),L"Local\\ETS2Pilot.Render.v1");
 if(!mapping)return SCS_RESULT_generic_error;
 memory=(Header*)MapViewOfFile(mapping,FILE_MAP_ALL_ACCESS,0,0,capacity+64);if(!memory)return SCS_RESULT_generic_error;
 memset(memory,0,64);memcpy(memory->magic,"ETS2REN1",8);memory->version=1;memory->size=64;memory->pid=GetCurrentProcessId();
 displayConfigured=configured();
 worker=CreateThread(nullptr,0,initialize,nullptr,0,nullptr);return worker?SCS_RESULT_ok:SCS_RESULT_generic_error;
}
extern "C" __declspec(dllexport) SCSAPI_VOID scs_telemetry_shutdown(){
 InterlockedExchange(&stopping,1);if(worker){WaitForSingleObject(worker,INFINITE);CloseHandle(worker);worker=nullptr;}
 if(target)MH_DisableHook(target);
 AcquireSRWLockExclusive(&lock);reset();if(memory){memory->status=0;UnmapViewOfFile(memory);memory=nullptr;}if(mapping){CloseHandle(mapping);mapping=nullptr;}ReleaseSRWLockExclusive(&lock);
 // Keep the disabled trampoline allocated until process exit to avoid racing in-flight Present calls.
}
