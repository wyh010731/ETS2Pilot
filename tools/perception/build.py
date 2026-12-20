"""Build pinned ETS2LA traffic provider with control execution removed; upstream stays intact."""
from pathlib import Path
import subprocess,os,json,hashlib,re

ROOT=Path(__file__).resolve().parents[2]
UPSTREAM=ROOT/'third_party/ets2la-plugin-162'
COMMIT='8a78f1509445278ce4448ae150c75121becd1383'

def main():
    commit=subprocess.check_output(['git','-C',str(UPSTREAM),'rev-parse','HEAD'],text=True).strip()
    if commit!=COMMIT: raise RuntimeError('Unexpected upstream commit; review ABI and build adaptations first')
    stage=ROOT/'.runtime/perception-build'; stage.mkdir(parents=True,exist_ok=True)
    output=ROOT/'output/perception'; output.mkdir(parents=True,exist_ok=True)
    source=(UPSTREAM/'src/core.cpp').read_text(encoding='utf-8-sig')
    # Remove the function as well as its call so this build cannot execute upstream control requests.
    start=source.index('    void CCore::override_inputs() const')
    end=source.index('    void CCore::update_plugin_state()',start)
    source=source[:start]+source[end:]
    source=source.replace('        this->override_inputs();','        // Perception-only build: input execution removed.')
    start=source.index('    void CCore::get_navigation_data() const')
    end=source.index('    void CCore::update_plugin_state()',start)
    source=source[:start]+'''    void CCore::get_navigation_data() const
    {
        RouteMemData data = {};
        uint32_t count=0;
        auto* gps=prism::gps_manager_t::get();
        if(gps && gps->simple_route_source.route_task) {
            auto& items=gps->simple_route_source.route_task->physical_route_items;
            if(items.size<=6000) {
                for(const auto& item:items) {
                    if(!item.node) { count=0; data={}; break; }
                    data.tasks[count++]={static_cast<long long>(item.node->uid),item.total_distance_till_end,item.total_time_till_end};
                }
            }
        }
        this->memory_manager_->write_route_mem(data);
        route_bridge::publish(&data,count);
    }

'''+source[end:]
    source=source.replace('        CCore::g_instance->tick();','        perception_health::begin();\n        CCore::g_instance->tick();\n        perception_health::end();')
    source=source.replace('    void CCore::destroy()\n    {','    void CCore::destroy()\n    {\n        route_bridge::close();\n        perception_health::close();')
    # Upstream constructor already allocates memory_manager_; do not leak it during init.
    needle='        this->memory_manager_ = new CMemoryHandler(scs_log_);'
    source=source.replace(needle,'        // Reuse memory manager allocated by constructor.')
    (stage/'core.cpp').write_text('#include "heartbeat.hpp"\n#include "route_bridge.hpp"\n'+source,encoding='utf-8')
    header=(UPSTREAM/'src/core.hpp').read_text(encoding='utf-8-sig').replace('CMemoryHandler *memory_manager_;','CMemoryHandler *memory_manager_ = nullptr;').replace('TrafficProcessor *traffic_processor_;','TrafficProcessor *traffic_processor_ = nullptr;')
    (stage/'core.hpp').write_text(header,encoding='utf-8')
    version=(UPSTREAM/'version.hpp.in').read_text(encoding='utf-8-sig')
    for k,v in dict(PLUGIN_VERSION_MAJOR='1',PLUGIN_VERSION_MINOR='62',PLUGIN_VERSION_PATCH='0',GAME_VERSION_MAJOR='1',GAME_VERSION_MINOR='62',GAME_VERSION_PATCH='x').items():version=version.replace('@'+k+'@',v)
    (stage/'version.hpp').write_text(version)
    # CMake's explicit source list, without Linux implementation. No dependency on installed CMake/MSVC.
    cmake=(UPSTREAM/'CMakeLists.txt').read_text(encoding='utf-8-sig')
    sources=re.findall(r'\./(src/[\w/\.]+\.cpp)',cmake)
    sources=[str(stage/'core.cpp') if s=='src/core.cpp' else str(UPSTREAM/s) for s in sources if not s.endswith('linux.cpp')]
    mix=UPSTREAM/'src/prism/input/input_mix.cpp'
    mix_source=mix.read_text(encoding='utf-8-sig')
    start=mix_source.index('input_mix_t* input_mix_t::get(') if 'input_mix_t* input_mix_t::get(' in mix_source else mix_source.index('input_mix_t* input_mix_t::get ')
    mix_source=mix_source[:start]+mix_source[start:].replace('return false;','return nullptr;',1)
    (stage/'input_mix.cpp').write_text(mix_source,encoding='utf-8')
    sources=[str(stage/'input_mix.cpp') if s==str(mix) else s for s in sources]
    target=output/'ets2pilot_perception.dll'
    command=[str(ROOT/'.runtime/toolchains/zig-x86_64-windows-0.14.1/zig.exe'),'c++',*sources,
        str(UPSTREAM/'ets2la_plugin.def'),'-target','x86_64-windows-gnu','-shared','-O2','-std=c++17',
        '-DFMT_HEADER_ONLY','-DUNICODE','-D_UNICODE','-Wno-dll-attribute-on-redeclaration',
        '-I'+str(stage),'-I'+str(ROOT/'tools/perception'),'-I'+str(UPSTREAM/'src'),
        '-I'+str(mix.parent),
        '-I'+str(UPSTREAM/'vendor/fmt/include'),'-I'+str(ROOT/'scs_sdk_1_14/include'),'-o',str(target)]
    env=os.environ.copy(); env['ZIG_GLOBAL_CACHE_DIR']=str(ROOT/'.runtime/toolchains/zig-cache')
    env['TEMP']=env['TMP']=str(ROOT/'.runtime/toolchains/tmp')
    subprocess.run(command,env=env,check=True)
    record=dict(repository='https://github.com/ETS2LA/plugin',commit=commit,game='1.62.x',read_only=True,
        adaptations=['remove override_inputs definition and execution','frame heartbeat/seqlock around upstream outputs','refresh and clear bounded route snapshot every frame','versioned route mapping','reuse constructor memory manager','initialize cleanup pointers','Clang pointer return compatibility'],
        sha256=hashlib.sha256(target.read_bytes()).hexdigest())
    (output/'build.json').write_text(json.dumps(record,indent=2)+'\n')
    print(target)

if __name__=='__main__':main()

