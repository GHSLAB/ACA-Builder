# 作者：willimxp
# 所属插件：ACA Builder
# 功能概述：
#   建筑剖视图
#   按对象所在的集合(users_collection)进行分层处理，每一层生成一个对应的bool cube
#   根据剖视图方案(section plan)的定义，对每个对象逐一应用boolean

import bpy
from mathutils import Vector
from .. import utils
from ..locale.i18n import _
from ..const import ACA_Consts as con
from .. import texture as mat

# 层级定义：按顺序定义各层的集合名称关键字
LAYER_NAMES = [
    con.COLL_NAME_BASE,      # 1-台基层
    con.COLL_NAME_PILLAR,    # 2-柱网层
    con.COLL_NAME_WALL,      # 3-装修层
    con.COLL_NAME_DOUGONG,   # 4-斗栱层
    con.COLL_NAME_BEAM,      # 5-梁架层
    con.COLL_NAME_RAFTER,    # 6-椽架层
    con.COLL_NAME_BOARD,     # 7-山花/望板
    con.COLL_NAME_TILE,      # 8-瓦作层
    con.COLL_NAME_BALCONY,   # 5-平坐层
]

def addSection(buildingObj: bpy.types.Object,
               sectionPlan: str = 'X+'):
    """
    添加剖视图
    不再需要合并，按集合分层处理，每层生成对应的bool cube
    
    参数:
        buildingObj: 建筑对象
        sectionPlan: 剖视方案，可选值：'X+', 'X-', 'Y+', 'Y-', 'A', 'B', 'C'
    """
    bData = buildingObj.ACA_data
    
    # 1、检查是否已经做过剖视 -----------------------
    if 'sectionPlan' in bData:
        prePlan = bData['sectionPlan']
        # 已剖视建筑删除原有剖视
        if prePlan is not None:
            delSection(buildingObj)
        # 如果剖视模式相同(同一个剖视按钮弹起)，不再做剖视
        if prePlan == sectionPlan:
            return
    
    # 2、按集合分层处理 -----------------------
    # 获取建筑的所有子对象（包括嵌套的子对象）
    allObjects = utils.getChildrenHierarchy(buildingObj)
    
    # 按集合分组
    layerObjects = {}
    for obj in allObjects:
        obj: bpy.types.Object
        # 跳过布尔对象
        if con.BOOL_SUFFIX in obj.name:
            continue
        # 获取对象所在的集合
        if not obj.users_collection:
            continue
        collName = obj.users_collection[0].name
        
        # 根据集合名称匹配层级
        for layerName in LAYER_NAMES:
            if layerName in collName:
                if layerName not in layerObjects:
                    layerObjects[layerName] = []
                layerObjects[layerName].append(obj)
                break
    
    # 3、为每一层创建布尔对象并应用剖视 -----------------------
    for layerName, objects in layerObjects.items():
        if not objects:
            continue
        
        # 获取该层的边界盒
        layerBounds = __getLayerBounds(objects)
        if layerBounds is None:
            continue
        
        # 获取该层的剖视方案配置（每层只计算一次）
        boolPlan = __getSectionPlan(
            buildingObj=buildingObj,
            layerName=layerName,
            boolDim=layerBounds['dimension'],
            boolCenter=layerBounds['center'],
            sectionType=sectionPlan,
        )
        
        # 如果不需要布尔，跳过该层
        if not boolPlan['bool']:
            continue
        
        # 创建该层的布尔对象
        boolObj = __createLayerBoolCube(
            buildingObj=buildingObj,
            layerName=layerName,
            bounds=layerBounds,
            boolPlan=boolPlan,
        )
        
        if boolObj is None:
            continue
        
        # 为该层的每个对象应用布尔修改器
        for obj in objects:
            utils.addModifierBoolean(
                name=con.POSTPROC_SECTION,
                object=obj,
                boolObj=boolObj,
                operation=boolPlan['operation'],
            )
    
    # 4、记录剖视状态 -----------------------
    buildingObj.ACA_data['sectionPlan'] = sectionPlan
    utils.focusObj(buildingObj)
    return

def __getLayerBounds(objects: list) -> dict:
    """
    获取一组对象的边界盒
    
    参数:
        objects: 对象列表
        
    返回:
        包含 min, max, center, dimension 的字典，或 None
    """
    if not objects:
        return None
    
    # 初始化最小/最大坐标
    min_co = Vector((float('inf'), float('inf'), float('inf')))
    max_co = Vector((float('-inf'), float('-inf'), float('-inf')))
    
    for obj in objects:
        obj: bpy.types.Object
        # 获取对象的世界坐标边界
        for corner in obj.bound_box:
            world_corner = obj.matrix_world @ Vector(corner)
            min_co.x = min(min_co.x, world_corner.x)
            min_co.y = min(min_co.y, world_corner.y)
            min_co.z = min(min_co.z, world_corner.z)
            max_co.x = max(max_co.x, world_corner.x)
            max_co.y = max(max_co.y, world_corner.y)
            max_co.z = max(max_co.z, world_corner.z)
    
    # 计算中心和尺寸
    center = (min_co + max_co) / 2
    dimension = max_co - min_co
    
    return {
        'min': min_co,
        'max': max_co,
        'center': center,
        'dimension': dimension,
    }

def __createLayerBoolCube(buildingObj: bpy.types.Object,
                          layerName: str,
                          bounds: dict,
                          boolPlan: dict) -> bpy.types.Object:
    """
    为指定层创建布尔立方体
    
    参数:
        buildingObj: 建筑对象
        layerName: 层级名称
        bounds: 边界盒信息
        boolPlan: 剖视方案配置
        
    返回:
        布尔对象，或 None
    """
    # 略作放大，确保完全覆盖
    sectionDim = bounds['dimension'] * Vector((1.1, 1.1, 1.1))
    
    # 创建布尔对象
    boolName = _('剖视') + '.' + layerName + con.BOOL_SUFFIX
    boolObj = utils.addCube(
        name=boolName,
        dimension=sectionDim,
        location=bounds['center'],
        parent=buildingObj,
    )
    
    # 布尔材质
    mat.paint(boolObj, boolPlan['mat'])
    
    # 布尔位移
    boolObj.location += boolPlan['offset']
    
    # 设置外观
    utils.hideObjFace(boolObj)
    utils.hideObj(boolObj)
    
    return boolObj

def __getSectionPlan(buildingObj: bpy.types.Object,
                     layerName: str,
                     boolDim: Vector,
                     boolCenter: Vector,
                     sectionType: str = 'X+') -> dict:
    """
    获取剖视方案配置
    
    参数:
        buildingObj: 建筑对象
        layerName: 层级名称
        boolDim: 布尔对象尺寸
        boolCenter: 布尔对象中心
        sectionType: 剖视类型
        
    返回:
        包含 bool, offset, operation, mat 的字典
    """
    # 载入数据
    bData = buildingObj.ACA_data
    
    # 区分是否为楼阁等组合对象
    if hasattr(bData, 'combo_type') and bData.combo_type in (con.COMBO_MAIN, con.COMBO_TERRACE):
        isComboNext = False
    else:
        isComboNext = True
    
    # Y剖面保留量
    Y_reserve = -0.35
    
    # 初始化剖视方案
    boolPlan = {
        'bool': False,
        'offset': Vector((0, 0, 0)),
        'operation': 'DIFFERENCE',
        'mat': con.M_STONE,
    }
    
    # Y剖面正方向
    if sectionType == 'Y+':
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            0,
            boolDim.y / 2 - Y_reserve - boolCenter.y,
            0
        ))
    # Y剖面负方向
    elif sectionType == 'Y-':
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            0,
            -boolDim.y / 2 + Y_reserve - boolCenter.y,
            0
        ))
    # X剖面正方向
    elif sectionType == 'X+':
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            boolDim.x / 2 - boolCenter.x,
            0,
            0
        ))
    # X剖面负方向
    elif sectionType == 'X-':
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            -boolDim.x / 2 - boolCenter.x,
            0,
            0
        ))
    # 穿墙透壁模式 A
    elif sectionType == 'A':
        boolPlan = __getSectionPlanA(
            layerName=layerName,
            boolDim=boolDim,
            boolCenter=boolCenter,
            isComboNext=isComboNext,
        )
    # 穿墙透壁模式 B
    elif sectionType == 'B':
        boolPlan = __getSectionPlanB(
            layerName=layerName,
            boolDim=boolDim,
            boolCenter=boolCenter,
            isComboNext=isComboNext,
            Y_reserve=Y_reserve,
        )
    # 穿墙透壁模式 C
    elif sectionType == 'C':
        boolPlan = __getSectionPlanC(
            layerName=layerName,
            boolDim=boolDim,
            boolCenter=boolCenter,
            isComboNext=isComboNext,
        )
    
    return boolPlan

def __getSectionPlanA(layerName: str,
                      boolDim: Vector,
                      boolCenter: Vector,
                      isComboNext: bool) -> dict:
    """
    获取穿墙透壁模式 A 的剖视方案
    
    参数:
        layerName: 层级名称
        boolDim: 布尔对象尺寸
        boolCenter: 布尔对象中心
        isComboNext: 是否为组合对象的上层
        
    返回:
        剖视方案字典
    """
    boolPlan = {
        'bool': False,
        'offset': Vector((0, 0, 0)),
        'operation': 'DIFFERENCE',
        'mat': con.M_STONE,
    }
    
    # 1-台基层，不裁剪
    if con.COLL_NAME_BASE in layerName:
        pass
    # 2-柱网层，不裁剪
    elif con.COLL_NAME_PILLAR in layerName:
        pass
    # 3-装修层，不裁剪
    elif con.COLL_NAME_WALL in layerName:
        pass
    # 4-斗栱层，不裁剪
    elif con.COLL_NAME_DOUGONG in layerName:
        pass
    # 5-梁架层，不裁剪
    elif con.COLL_NAME_BEAM in layerName:
        pass
    # 6-椽架层
    elif con.COLL_NAME_RAFTER in layerName:
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            boolDim.x * 0.5 - boolCenter.x,
            -boolDim.y * 0.5,
            0,
        ))
        boolPlan['mat'] = con.M_WOOD
    # 7-山花望板层
    elif con.COLL_NAME_BOARD in layerName:
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            boolDim.x * 0.4 - boolCenter.x,
            0,
            0,
        ))
        boolPlan['mat'] = con.M_WOOD
    # 8-瓦作层，裁剪整个右侧
    elif con.COLL_NAME_TILE in layerName:
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            boolDim.x * 0.35 - boolCenter.x,
            0,
            0,
        ))
        boolPlan['mat'] = con.M_STONE
    
    return boolPlan

def __getSectionPlanB(layerName: str,
                      boolDim: Vector,
                      boolCenter: Vector,
                      isComboNext: bool,
                      Y_reserve: float) -> dict:
    """
    获取穿墙透壁模式 B 的剖视方案
    
    参数:
        layerName: 层级名称
        boolDim: 布尔对象尺寸
        boolCenter: 布尔对象中心
        isComboNext: 是否为组合对象的上层
        Y_reserve: Y方向保留量
        
    返回:
        剖视方案字典
    """
    boolPlan = {
        'bool': False,
        'offset': Vector((0, 0, 0)),
        'operation': 'DIFFERENCE',
        'mat': con.M_STONE,
    }
    
    # 1-台基层
    if con.COLL_NAME_BASE in layerName:
        if not isComboNext:
            # 底层，不裁剪
            pass
        else:
            # 上层楼板裁剪1/4
            boolPlan['bool'] = True
            boolPlan['offset'] = Vector((
                boolDim.x * 0.5 - boolCenter.x,
                -boolDim.y * 0.5 + Y_reserve,
                0
            ))
            boolPlan['mat'] = con.M_STONE
    # 2-柱网层
    elif con.COLL_NAME_PILLAR in layerName:
        # 判断combo对象
        if isComboNext:
            boolZ = 0
        else:
            boolZ = boolDim.z * 0.3
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            boolDim.x * 0.5 - boolCenter.x,
            -boolDim.y * 0.5 + Y_reserve,
            boolZ
        ))
        boolPlan['mat'] = con.M_WOOD
    # 3-装修层
    elif con.COLL_NAME_WALL in layerName:
        # 判断combo对象
        if isComboNext:
            boolZ = 0
        else:
            boolZ = boolDim.z * 0.2
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            boolDim.x * 0.5 - boolCenter.x,
            -boolDim.y * 0.5 + Y_reserve,
            boolZ,
        ))
        boolPlan['mat'] = con.M_STONE
    # 4-斗栱层
    elif con.COLL_NAME_DOUGONG in layerName:
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            boolDim.x * 0.5 - boolCenter.x,
            -boolDim.y * 0.5 + Y_reserve,
            0,
        ))
        boolPlan['mat'] = con.M_WOOD
    # 5-梁架层
    elif con.COLL_NAME_BEAM in layerName:
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            boolDim.x * 0.5 - boolCenter.x,
            -boolDim.y * 0.5 + Y_reserve,
            0,
        ))
        boolPlan['mat'] = con.M_WOOD
    # 6-椽架层
    elif con.COLL_NAME_RAFTER in layerName:
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            boolDim.x * 0.5 - boolCenter.x,
            -boolDim.y * 0.5,
            0,
        ))
        boolPlan['mat'] = con.M_WOOD
    # 7-山花望板层
    elif con.COLL_NAME_BOARD in layerName:
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            boolDim.x * 0.4 - boolCenter.x,
            0,
            0,
        ))
        boolPlan['mat'] = con.M_WOOD
    # 8-瓦作层，裁剪整个右侧
    elif con.COLL_NAME_TILE in layerName:
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            boolDim.x * 0.35 - boolCenter.x,
            0,
            0,
        ))
        boolPlan['mat'] = con.M_STONE
    # 9-平座层，裁剪1/4
    elif con.COLL_NAME_BALCONY in layerName:
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            boolDim.x * 0.5 - boolCenter.x,
            -boolDim.y * 0.5,
            0,
        ))
        boolPlan['mat'] = con.M_STONE
    
    return boolPlan

def __getSectionPlanC(layerName: str,
                      boolDim: Vector,
                      boolCenter: Vector,
                      isComboNext: bool) -> dict:
    """
    获取穿墙透壁模式 C 的剖视方案
    
    参数:
        layerName: 层级名称
        boolDim: 布尔对象尺寸
        boolCenter: 布尔对象中心
        isComboNext: 是否为组合对象的上层
        
    返回:
        剖视方案字典
    """
    boolPlan = {
        'bool': False,
        'offset': Vector((0, 0, 0)),
        'operation': 'DIFFERENCE',
        'mat': con.M_STONE,
    }
    
    # 1-台基层
    if con.COLL_NAME_BASE in layerName:
        if not isComboNext:
            # 底层，不裁剪
            pass
        else:
            # 上层楼板裁剪一半
            boolPlan['bool'] = True
            boolPlan['offset'] = Vector((
                boolDim.x * 0.5 - boolCenter.x,
                0,
                0
            ))
            boolPlan['mat'] = con.M_STONE
    # 2-柱网层
    elif con.COLL_NAME_PILLAR in layerName:
        # 判断combo对象
        if isComboNext:
            boolZ = 0
        else:
            boolZ = boolDim.z * 0.3
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            boolDim.x * 0.5 - boolCenter.x,
            0,
            boolZ
        ))
        boolPlan['mat'] = con.M_WOOD
    # 3-装修层
    elif con.COLL_NAME_WALL in layerName:
        # 判断combo对象
        if isComboNext:
            boolZ = 0
        else:
            boolZ = boolDim.z * 0.2
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            boolDim.x * 0.5 - boolCenter.x,
            0,
            boolZ,
        ))
        boolPlan['mat'] = con.M_STONE
    # 4-斗栱层
    elif con.COLL_NAME_DOUGONG in layerName:
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            boolDim.x * 0.5 - boolCenter.x,
            0,
            0,
        ))
        boolPlan['mat'] = con.M_WOOD
    # 5-梁架层
    elif con.COLL_NAME_BEAM in layerName:
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            boolDim.x * 0.5 - boolCenter.x,
            0,
            0,
        ))
        boolPlan['mat'] = con.M_WOOD
    # 6-椽架层
    elif con.COLL_NAME_RAFTER in layerName:
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            boolDim.x * 0.5 - boolCenter.x,
            0,
            0,
        ))
        boolPlan['mat'] = con.M_WOOD
    # 7-山花望板层
    elif con.COLL_NAME_BOARD in layerName:
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            boolDim.x * 0.4 - boolCenter.x,
            0,
            0,
        ))
        boolPlan['mat'] = con.M_WOOD
    # 8-瓦作层，裁剪整个右侧
    elif con.COLL_NAME_TILE in layerName:
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            boolDim.x * 0.35 - boolCenter.x,
            0,
            0,
        ))
        boolPlan['mat'] = con.M_STONE
    # 9-平座层，裁剪一半
    elif con.COLL_NAME_BALCONY in layerName:
        boolPlan['bool'] = True
        boolPlan['offset'] = Vector((
            boolDim.x * 0.5 - boolCenter.x,
            0,
            0,
        ))
        boolPlan['mat'] = con.M_STONE
    
    return boolPlan

def delSection(obj: bpy.types.Object):
    """
    删除剖视图
    清除所有剖视相关的布尔修改器和布尔对象
    
    参数:
        obj: 建筑对象
    """
    # 获取建筑的所有子对象（包括嵌套的子对象）
    allObjects = utils.getChildrenHierarchy(obj)
    allObjects.append(obj)
    
    # 收集所有布尔对象
    boolObjs = []
    
    for child in allObjects:
        child: bpy.types.Object
        
        # 删除名为 'Section' 的布尔修改器
        mod = child.modifiers.get(con.POSTPROC_SECTION)
        if mod is not None:
            # 记录布尔对象
            if hasattr(mod, 'object') and mod.object is not None:
                boolObj = mod.object
                if boolObj not in boolObjs:
                    boolObjs.append(boolObj)
            # 删除修改器
            child.modifiers.remove(mod)
    
    # 删除布尔对象
    for boolObj in boolObjs:
        utils.delObject(boolObj)
    
    # 取消剖视状态
    bData = obj.ACA_data
    bData['sectionPlan'] = None
    return
