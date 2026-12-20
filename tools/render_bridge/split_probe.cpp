// Standalone GPU proof: split a two-view texture before presenting either image.
// No game hooks, no window capture, no game memory access.
#include <windows.h>
#include <d3d11.h>
#include <d3dcompiler.h>
#include <cstdio>
#include <cstdlib>
#include <vector>
#include <wrl/client.h>
using Microsoft::WRL::ComPtr;
static void check(HRESULT result,const char* stage) {
    if(FAILED(result)) { std::fprintf(stderr,"%s failed: %08lx\n",stage,(unsigned long)result); std::exit(1); }
}
int main() {
    constexpr UINT width=128,height=64;
    ComPtr<ID3D11Device> device;ComPtr<ID3D11DeviceContext> context;
    D3D_FEATURE_LEVEL level;
    HRESULT hr=D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,0,nullptr,0,D3D11_SDK_VERSION,&device,&level,&context);
    const bool warp=FAILED(hr);
    if(warp) hr=D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_WARP,nullptr,0,nullptr,0,D3D11_SDK_VERSION,&device,&level,&context);
    check(hr,"device");
    std::vector<UINT> pixels(width*height);
    for(UINT y=0;y<height;++y) for(UINT x=0;x<width;++x)
        pixels[y*width+x]=x<width/2 ? 0xff0000ffu : 0xff00ff00u;
    D3D11_TEXTURE2D_DESC desc{};
    desc.Width=width;desc.Height=height;desc.MipLevels=desc.ArraySize=1;
    desc.Format=DXGI_FORMAT_R8G8B8A8_UNORM;desc.SampleDesc.Count=1;
    desc.Usage=D3D11_USAGE_DEFAULT;desc.BindFlags=D3D11_BIND_SHADER_RESOURCE;
    D3D11_SUBRESOURCE_DATA initial{pixels.data(),width*4,0};
    ComPtr<ID3D11Texture2D> input,display,sensor;
    check(device->CreateTexture2D(&desc,&initial,&input),"input");
    desc.BindFlags=D3D11_BIND_UNORDERED_ACCESS;
    check(device->CreateTexture2D(&desc,nullptr,&display),"display");
    desc.Width=width/2;
    check(device->CreateTexture2D(&desc,nullptr,&sensor),"sensor");
    ComPtr<ID3D11ShaderResourceView> srv;
    ComPtr<ID3D11UnorderedAccessView> displayView,sensorView;
    check(device->CreateShaderResourceView(input.Get(),nullptr,&srv),"SRV");
    check(device->CreateUnorderedAccessView(display.Get(),nullptr,&displayView),"display UAV");
    check(device->CreateUnorderedAccessView(sensor.Get(),nullptr,&sensorView),"sensor UAV");
    const char shader[]=R"(
Texture2D<float4> source : register(t0);
RWTexture2D<float4> screen : register(u0);
RWTexture2D<float4> camera : register(u1);
[numthreads(8,8,1)] void main(uint3 p:SV_DispatchThreadID) {
 uint w,h;source.GetDimensions(w,h);
 if(p.x<w && p.y<h) screen[p.xy]=source.Load(int3(p.x/2,p.y,0));
 if(p.x<w/2 && p.y<h) camera[p.xy]=source.Load(int3(p.x+w/2,p.y,0));
})";
    ComPtr<ID3DBlob> code,error;
    hr=D3DCompile(shader,sizeof(shader)-1,nullptr,nullptr,nullptr,"main","cs_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&error);
    if(FAILED(hr) && error) std::fprintf(stderr,"%s",(const char*)error->GetBufferPointer());
    check(hr,"shader compile");
    ComPtr<ID3D11ComputeShader> compute;
    check(device->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&compute),"compute shader");
    ID3D11ShaderResourceView* sources[]={srv.Get()};
    ID3D11UnorderedAccessView* outputs[]={displayView.Get(),sensorView.Get()};
    context->CSSetShader(compute.Get(),nullptr,0);context->CSSetShaderResources(0,1,sources);
    context->CSSetUnorderedAccessViews(0,2,outputs,nullptr);
    context->Dispatch((width+7)/8,(height+7)/8,1);
    ID3D11UnorderedAccessView* nullOutputs[2]={};ID3D11ShaderResourceView* nullSource[1]={};
    context->CSSetUnorderedAccessViews(0,2,nullOutputs,nullptr);context->CSSetShaderResources(0,1,nullSource);
    for(int index=0;index<2;++index) {
        ID3D11Texture2D* texture=index==0?display.Get():sensor.Get();
        texture->GetDesc(&desc);desc.BindFlags=0;desc.Usage=D3D11_USAGE_STAGING;desc.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
        ComPtr<ID3D11Texture2D> staging;
        check(device->CreateTexture2D(&desc,nullptr,&staging),"readback texture");
        context->CopyResource(staging.Get(),texture);
        D3D11_MAPPED_SUBRESOURCE mapped{};check(context->Map(staging.Get(),0,D3D11_MAP_READ,0,&mapped),"readback");
        const UINT expected=index==0?0xff0000ffu:0xff00ff00u;
        UINT bad=0;
        for(UINT y=0;y<desc.Height;++y) for(UINT x=0;x<desc.Width;++x)
            if(((const UINT*)((const char*)mapped.pData+y*mapped.RowPitch))[x]!=expected) ++bad;
        context->Unmap(staging.Get(),0);
        if(bad) { std::fprintf(stderr,"cross-view contamination: %u pixels\n",bad);return 2; }
    }
    std::printf("PASS: %s D3D11; display contains only left view, sensor only right view. Synthetic input, not ETS2 verification.\n",warp?"WARP":"hardware");
}
