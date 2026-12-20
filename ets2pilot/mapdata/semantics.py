"""Explicit feature observations; unknown geometry retains unknown semantics."""
import json
from pathlib import Path

OBSERVATIONS=json.loads((Path(__file__).resolve().parents[2]/'data/map-semantics.json').read_text(encoding='utf-8'))
MARKING_RULE=dict(role='lane_marking',collision=False,crossable=True,evidence='user_road_template_line_rule',note='用户指定道路模板line按可跨车道标线处理，非碰撞文件自动解析')

RULES={
    'line':MARKING_RULE,
    'line_outline':dict(role='unknown_mesh_outline',collision=None,crossable=None,evidence='mesh_perimeter_only',note='网格轮廓不等于碰撞体，也不等于可见实线；需碰撞资源或实机确认'),
    'paint_edge_candidate':dict(role='paint_boundary_candidate',collision=False,crossable=None,evidence='marking_geometry_candidate',note='标线候选边缘，不是物理路沿；是否允许跨越尚未识别'),
    'road_surface_edge':dict(role='road_surface_boundary',collision=None,crossable=None,evidence='surface_mesh_edge',note='路面几何边缘，不证明存在墙体/护栏/路沿碰撞'),
}

def observation(identity,kind):return OBSERVATIONS.get(identity) or RULES.get(kind)

def display_kind(identity,kind):
    item=observation(identity,kind)
    if item:
        if item['collision'] is True:return 'physical_boundary'
        if item['role']=='lane_marking' and item['crossable'] is True:return 'crossable_marking'
    return kind
