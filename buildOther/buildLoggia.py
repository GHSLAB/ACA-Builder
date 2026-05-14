# 作者：willimxp
# 所属插件：ACA Builder
# 功能概述：
#   回廊的营造
import bpy
import math
from mathutils import Vector

from .. import utils
from ..const import ACA_Consts as con
from ..locale.i18n import _
from ..data import ACA_data_obj as acaData
from .. import buildFloor
from ..postproc import buildingSplice
from ..tools.boundbox import update_boundbox,fitBoundBox
from .. postproc import buildingCombo

# 展UV的类型
class EXTEND_TYPE:
    LINE = 'I'      # 一字延伸
    CORNER = 'L'    # 转角延伸
    BRANCH = 'T'    # 分支延伸
    CROSS = 'X'     # 十字延伸

# 计算有效方向索引
def __getEffectiveIndex(buildingObj:bpy.types.Object,
                        dir:str,
                        dirType:str = 'corner'):
    """
    计算有效方向索引，考虑建筑旋转的影响
    
    参数:
        buildingObj: 建筑对象
        dir: 方向（corner: NE/SE/SW/NW, linear: N/E/S/W）
        dirType: 方向类型 ('corner' 或 'linear')
    
    返回:
        int: 有效方向索引 (0-3)
             corner: NE=0, SE=1, SW=2, NW=3
             linear: N=0, E=1, S=2, W=3
    """
    # 将旋转角度标准化为0, 1, 2, 3（分别对应0°, 90°, 180°, 270°）
    zRot = buildingObj.rotation_euler.z
    baseDeg = math.degrees(zRot) % 360
    rotIndex = round(baseDeg / 90) % 4
    
    # 方向索引
    if dirType == 'corner':
        dirIndex = {'NE': 0, 'SE': 1, 'SW': 2, 'NW': 3}[dir]
    else:  # linear
        dirIndex = {'N': 0, 'E': 1, 'S': 2, 'W': 3}[dir]
    
    # 有效索引 = (方向索引 + 旋转索引) % 4
    # effectiveIndex表示"相对于建筑自身的有效方向"
    # 原理：建筑旋转后，世界坐标的延伸方向相对于建筑自身会发生变化
    return (dirIndex + rotIndex) % 4

# 回廊延伸
@update_boundbox
def loggia_extend(contextObj:bpy.types.Object,
                  dir = 'E', # 方向：东E南N西W北S
                  ):
    # 1、准备 -----------------------
    # 验证是否选中建筑
    loggia,bData,oData = utils.getRoot(contextObj)
    if loggia is None:
        utils.popMessageBox(_("请选中建筑"))
        return {'CANCELLED'}

    # 验证是否建立了Combo
    comboObj = utils.getComboRoot(loggia)
    if comboObj is None:
        # 新建Combo根节点
        comboObj = buildingCombo.addComboLevel(
            buildingObj=loggia,
            comboName = _('回廊组合')
        )
    
    # 判断延伸类型：I,L,T,X
    extendType = __getExtendType(loggia,dir)
    if extendType is None:
        utils.popMessageBox(_("无法判断的延伸类型(I/L/T/X)"))
        return {'CANCELLED'}

    # 区分原廊间和转角廊间
    loggiaBase = None
    loggiaCorner = None
    # I延伸和L延伸从原廊间延伸
    if extendType in (EXTEND_TYPE.LINE,
                      EXTEND_TYPE.CORNER):
        loggiaBase = loggia
    # T延伸和X延伸从转角廊间延伸
    else:
        loggiaCorner = loggia
        # 反查原廊间
        # 生成L转角时记录，参见__signLoggiaCorner
        cornerData:acaData = loggiaCorner.ACA_data
        loggiaBase_id = cornerData.combo_children[0].id
        loggiaBase = utils.getObjByID(loggiaBase_id)

    # 2、添加L转角，或更新T转角/X转角 ---------------------------
    # 计算有效方向索引
    effectiveIndex = None
    if extendType == EXTEND_TYPE.CORNER:
        # L转角延伸：使用corner类型方向
        effectiveIndex = __getEffectiveIndex(loggiaBase, dir, 'corner')
    elif extendType == EXTEND_TYPE.LINE:
        # 一字延伸：使用linear类型方向
        effectiveIndex = __getEffectiveIndex(loggiaBase, dir, 'linear')
    
    # L形转角
    if extendType == EXTEND_TYPE.CORNER: 
        # 添加转角回廊
        loggiaCorner = __add_loggia_corner(
            loggiaBase = loggiaBase,
            dir = dir,
            effectiveIndex = effectiveIndex,
        )
    
    # T转角或X转角
    if extendType in (EXTEND_TYPE.BRANCH,EXTEND_TYPE.CROSS):
        # 更新转角回廊的样式
        loggiaCorner = __update_loggia_corner(
            loggiaCorner = loggiaCorner,
            dir = dir,
        )
    
    # 3、添加延伸廊间 -----------------------
    # 一字延伸，L延伸，T延伸，X延伸都在这里建立最后一个延伸的廊间
    # 其中自动进行了瓦面的拼接
    loggiaNew = __add_loggia_extend(
        loggiaBase = loggiaBase,
        loggiaCorner = loggiaCorner,
        extendType = extendType,
        dir = dir,
        effectiveIndex = effectiveIndex,
    )

    # 4、转角结果的记录和标注 -------------------
    # 各种场景下都标注新回廊
    __signLoggiaNew(loggiaBase,loggiaNew, dir)

    # 一字延伸，L延伸，标注原廊间
    if extendType in (EXTEND_TYPE.LINE,
                      EXTEND_TYPE.CORNER):
        __signLoggiaBase(loggiaBase, dir)
    
    # L延伸、T延伸、X延伸，标准转角回廊
    if extendType in (EXTEND_TYPE.CORNER,
                      EXTEND_TYPE.BRANCH,
                      EXTEND_TYPE.CROSS):
        # 标识转角与廊间的关联，以便在做T形或X形交叉时找回参考廊间
        __signLoggiaCorner(loggiaCorner,
                            loggiaBase,
                            loggiaNew,
                            extendType,
                            dir)

    # 5、转角闭合判断 ----------------------------- 
    # 收集需要更新边框的对象
    modifiedObjs = set()
    modifiedObjs.add(loggiaBase)
    modifiedObjs.add(loggiaNew)
    if loggiaCorner is not None:
        modifiedObjs.add(loggiaCorner)
    
    # 尝试闭合廊间与廊间的碰撞
    # 可能是在一字延伸时触发
    # 也可能是经过转角时触发
    connectedObjs = __connect_loggia_loggia(loggiaNew,dir)
    if connectedObjs:
        modifiedObjs.update(connectedObjs)

    # 尝试闭合转角处的碰撞
    # 可能时从转角延伸到廊间，
    # 也可能时一字延伸碰撞到廊间
    if not connectedObjs:
        # 如果廊间已经闭合过，则不再触发转角闭合，避免修改了原来的转角
        connectedObjs = __connect_loggia_corner(loggiaNew,dir)
        if connectedObjs:
            modifiedObjs.update(connectedObjs)

    # 尝试闭合开放的转角
    connectedObjs = __connect_open_corner(loggiaNew,dir)
    if connectedObjs:
        modifiedObjs.update(connectedObjs)
    
    # 6、完成 -----------------------
    for obj in modifiedObjs:
        # 统一更新所有被修改对象的边框
        fitBoundBox(obj)
        # 统一横行螭吻显示(如果有的化)
        __setLoggiaChiwen(obj,dir)
    
    # 聚焦在新的回廊
    utils.focusObj(loggiaNew)

    return {'FINISHED'}

# 生成回廊转角
def __add_loggia_corner(loggiaBase:bpy.types.Object,
                        dir,
                        effectiveIndex:int):
    bData:acaData = loggiaBase.ACA_data

    # 1、创建转角回廊 -----------------------------
    comboObj = utils.getComboRoot(loggiaBase)
    # 创建转角根节点
    loggiaCorner:bpy.types.Object = buildFloor.__addBuildingRoot(
            _('回廊转角')
            ,comboObj=comboObj # 传入combo对象做为父对象
        )
    # 从原回廊同步设置
    from ..postproc import buildingCombo
    buildingCombo.syncData(
        fromBuilding=loggiaBase,
        toBuilding=loggiaCorner,
    )
    # 重新设置转角柱网
    cornerData:acaData = loggiaCorner.ACA_data
    cornerData['combo_type'] = con.COMBO_LOGGIA_CORNER
    cornerData['x_rooms'] = cornerData.y_rooms
    cornerData['x_1'] = cornerData.y_1
    cornerData['x_2'] = cornerData.y_2
    cornerData['x_3'] = cornerData.y_3
    cornerData['x_4'] = cornerData.y_3

    # 2、控制位移 -----------------------------
    # 位移基于世界坐标方向和廊间朝向
    # 判断廊间是横版还是竖版
    zRot = loggiaBase.rotation_euler.z
    if (abs(zRot - math.radians(0)) < 0.001
        or abs(zRot - math.radians(180)) < 0.001):
        isWE = True
    else:
        isWE = False

    offset_corner = bData.x_total/2 + bData.y_total/2
    # 横版，在廊间左右做转角
    if isWE:
        if dir in ('NE','SE'):
            offset_v = Vector((offset_corner,0,0))
        else:  # NW, SW
            offset_v = Vector((-offset_corner,0,0))
    # 竖版，在廊间上下做转角
    else:
        if dir in ('NW','NE'):
            offset_v = Vector((0,offset_corner,0))
        else:  # SW, SE
            offset_v = Vector((0,-offset_corner,0))
    loggiaCorner.location = loggiaBase.location + offset_v 

    # 2.5、控制旋转 -----------------------------
    # 转角保持与原廊间相同的旋转角度
    loggiaCorner.rotation_euler.z = loggiaBase.rotation_euler.z

    # 3、生成转角
    buildFloor.buildFloor(loggiaCorner)
    
    # 4、拼接裁剪
    buildingSplice.addSplice(
        fromBuilding=loggiaBase,
        toBuilding=loggiaCorner,
        spliceType='diagonal',
        dir=dir,
        effectiveIndex=effectiveIndex,
    )

    return loggiaCorner

# 更新转角
# 用于在转角上做丁字或十字交叉
# 通过调用buildingSplice中的__union_T_loggia和__union_X_loggia实现
def __update_loggia_corner(loggiaCorner:bpy.types.Object,
                           dir=''):
    bData:acaData = loggiaCorner.ACA_data
    
    # 转角链接的廊间数量
    linkCount = len(bData.combo_children)

    # 锁定在转角目录中
    utils.focusCollByObj(loggiaCorner)

    # 做丁字交叉
    if linkCount == 2:
        # 判断丁字方向tdir
        # 已有的2个廊间，加上将要做的第3的廊间，推断丁字方向
        cornerLinked = bData.loggia_sign + '/' + dir
        # 丁字方向，丁头顶不出头的方向
        tdir = ''
        if 'N' not in cornerLinked:
            tdir = 'N'
        elif 'S' not in cornerLinked:
            tdir = 'S'
        elif 'W' not in cornerLinked:
            tdir = 'W'
        elif 'E' not in cornerLinked:
            tdir = 'E'
        
        # 计算丁字方向的有效索引
        tEffectiveIndex = __getEffectiveIndex(loggiaCorner, tdir, 'linear')
        
        # 调用buildingSplice中的丁字交叉函数
        buildingSplice.addSplice(
            fromBuilding=loggiaCorner,
            spliceType='T_loggia',
            dir=tdir,
            effectiveIndex=tEffectiveIndex,
        )

    # 做十字交叉
    if linkCount == 3:
        # 计算十字方向的有效索引（使用dir参数）
        xEffectiveIndex = __getEffectiveIndex(loggiaCorner, dir, 'linear')
        
        # 调用buildingSplice中的十字交叉函数
        buildingSplice.addSplice(
            fromBuilding=loggiaCorner,
            spliceType='X_loggia',
            effectiveIndex=xEffectiveIndex,
        )

    return loggiaCorner

# 向指定方向延伸一个廊间
def __add_loggia_extend(loggiaBase:bpy.types.Object,
                        loggiaCorner:bpy.types.Object,
                        extendType, # 延伸类型：I,L,T,X
                        dir, # 延伸方向：N,S,W,E
                        effectiveIndex:int,
                        ):
    bData:acaData = loggiaBase.ACA_data

    # 1、基于原廊间复制 --------------------------------
    loggiaNew = utils.copyBuilding(loggiaBase)

    # 数据初始化
    mData:acaData = loggiaNew.ACA_data
    mData['aca_id'] = utils.generateID()
    # 清除方向标识
    mData['loggia_sign'] = ''

    # 清除复制后的拼接修改器
    buildingSplice.clearSpliceModifiers(loggiaNew)

    # 2、控制位移 --------------------------------
    # 如果为分支，先将参考廊间对齐转角
    if extendType in (EXTEND_TYPE.BRANCH,
                      EXTEND_TYPE.CROSS):
        loggiaNew.location = loggiaCorner.location 
        offset = bData.x_total/2 - bData.y_total/2
        if dir == 'E': # 东
            loggiaNew.location.x -= offset
        elif dir == 'W': # 西
            loggiaNew.location.x += offset
        elif dir == 'N': # 北
            loggiaNew.location.y -= offset
        elif dir == 'S': # 南
            loggiaNew.location.y += offset

    # 一字延伸
    if dir == 'E': # 东
        loggiaNew.location.x += bData.x_total
    elif dir == 'W': # 西
        loggiaNew.location.x -= bData.x_total
    elif dir == 'N': # 北
        loggiaNew.location.y += bData.x_total
    elif dir == 'S': # 南
        loggiaNew.location.y -= bData.x_total

    # L转角
    offset = bData.x_total/2 + bData.y_total/2
    offset_v = Vector((offset,offset,0))
    if dir == 'NE':
        loggiaNew.location += offset_v * Vector((1,1,1))
    if dir == 'NW':
        loggiaNew.location += offset_v * Vector((-1,1,1))
    if dir == 'SE':
        loggiaNew.location += offset_v * Vector((1,-1,1))
    if dir == 'SW':
        loggiaNew.location += offset_v * Vector((-1,-1,1))

    # 3、控制旋转 --------------------------------
    # 3.1、L转角基于原廊间角度旋转
    if extendType == EXTEND_TYPE.CORNER:
        # 将旋转角度标准化
        zRot = loggiaBase.rotation_euler.z
        baseDeg = math.degrees(zRot) % 360
        baseDeg = round(baseDeg / 90) * 90
        
        # 根据有效索引确定新廊间的旋转方向
        # effectiveIndex 0, 2 → 顺时针旋转(+90°)
        # effectiveIndex 1, 3 → 逆时针旋转(-90°)
        if effectiveIndex in (0, 2):
            newDeg = (baseDeg + 90) % 360
        else:
            newDeg = (baseDeg - 90) % 360
        
        loggiaNew.rotation_euler.z = math.radians(newDeg)
    
    # 3.2、T转角/X转角，按延伸方向
    if extendType in (EXTEND_TYPE.BRANCH,
                      EXTEND_TYPE.CROSS):
        if dir in ('W','E'):
            loggiaNew.rotation_euler.z = 0
        else:
            loggiaNew.rotation_euler.z = math.radians(90)

    # 4、拼接裁剪
    # 一字延伸
    if extendType == EXTEND_TYPE.LINE:
        # 悬山挑出做裁剪
        buildingSplice.addSplice(
            fromBuilding=loggiaBase,
            toBuilding=loggiaNew,
            spliceType='extend'
        )

    # L转角
    if extendType == EXTEND_TYPE.CORNER:
        # 悬山挑出做裁剪，L转角直接用两个廊间处理
        buildingSplice.addSplice(
            fromBuilding=loggiaBase,
            toBuilding=loggiaNew,
            spliceType='extend'
        )

        # 两个瓦面在45度方向进行裁剪拼接
        buildingSplice.addSplice(
            fromBuilding=loggiaBase,
            toBuilding=loggiaNew,
            spliceType='corner'
        )
    
    # T转角/X转角
    if extendType in (EXTEND_TYPE.BRANCH,
                      EXTEND_TYPE.CROSS):
        # 悬山挑出做裁剪，T转角用转角处理（实际不会处理）
        buildingSplice.addSplice(
            fromBuilding=loggiaCorner,
            toBuilding=loggiaNew,
            spliceType='extend'
        )

        # 尝试与转角每个相连廊间做裁剪
        # 有的能裁剪到，有的不需要裁剪
        cornerData:acaData = loggiaCorner.ACA_data
        linkLoggiaList = cornerData.combo_children
        for linkLoggia in linkLoggiaList:
            loggiaLink = utils.getObjByID(linkLoggia.id)
            buildingSplice.addSplice(
                fromBuilding= loggiaLink,
                toBuilding= loggiaNew,
                spliceType='corner'
            )

    return loggiaNew

# 转角闭合判断，做转角时连接廊间和廊间
def __connect_loggia_loggia(loggiaNew:bpy.types.Object,dir):
    """
    转角闭合判断：廊间与廊间的连接
    
    当新廊间与现有廊间相邻时，进行延伸拼接处理
    
    参数:
        loggiaNew: 新建的廊间对象
        dir: 延伸方向
    
    返回:
        list: 被修改的廊间对象列表，或None
    """
    bData:acaData = loggiaNew.ACA_data

    # 遍历查找相邻廊间
    comboObj = utils.getComboRoot(loggiaNew)
    loggiaConnect = None
    for loggiaObj in comboObj.children:
        # 跳过新建的廊间
        if loggiaObj == loggiaNew: continue

        # 仅遍历廊间（跳过转角等其他类型）
        if loggiaObj.ACA_data.combo_type != con.COMBO_LOGGIA:
            continue

        # 计算廊间距离，判断是否相邻
        # 只取3位小数，否则无法比较
        loggiaLoc = utils.round_vector(loggiaObj.location)
        newLoggiaLoc = utils.round_vector(loggiaNew.location)
        distance = utils.getVectorDistance(loggiaLoc,newLoggiaLoc)
        roomdis = bData.x_total
        # 判断新廊间与现有廊间是否接近（面阔宽度）
        if distance - roomdis < 0.001:
            # 判断该廊间是否为已连接的相邻廊间
            if dir == 'W':
                # 向左延伸时，相连廊间在右侧
                if (loggiaLoc.x > newLoggiaLoc.x 
                    and abs(loggiaLoc.y - newLoggiaLoc.y) < 0.001):
                    continue
            if dir == 'E':
                # 向右延伸时，相连廊间在左侧
                if (loggiaLoc.x < newLoggiaLoc.x 
                    and abs(loggiaLoc.y - newLoggiaLoc.y) < 0.001):
                    continue
            if dir == 'N':
                # 向上延伸时，相连廊间在下侧
                if (loggiaLoc.y < newLoggiaLoc.y 
                    and abs(loggiaLoc.x - newLoggiaLoc.x) < 0.001):
                    continue
            if dir == 'S':
                # 向下延伸时，相连廊间在上侧
                if (loggiaLoc.y > newLoggiaLoc.y 
                    and abs(loggiaLoc.x - newLoggiaLoc.x) < 0.001):
                    continue
            loggiaConnect = loggiaObj
            break
    
    # 未找到相邻廊间，退出
    if loggiaConnect is None: return
    # print("找到待闭合廊间：" + loggiaConnect.name)

    # 调用buildingSplice进行延伸拼接
    buildingSplice.addSplice(
        fromBuilding=loggiaNew,
        toBuilding=loggiaConnect,
        spliceType='extend',
    )
    
    # 新廊间继承重叠廊间的标识
    connected_sign = loggiaConnect.ACA_data.loggia_sign
    new_sign =  loggiaNew.ACA_data.loggia_sign
    loggiaNew.ACA_data['loggia_sign'] += connected_sign
    loggiaConnect.ACA_data['loggia_sign'] += new_sign

    # print("廊间与廊间的闭合")
    return [loggiaNew, loggiaConnect]

# 延伸时，尝试连接廊间和转角
def __connect_loggia_corner(loggiaNew:bpy.types.Object,
                            dir):
    """
    廊间与转角的连接
    
    当新廊间与现有转角相邻时，进行转角拼接处理
    
    参数:
        loggiaNew: 新建的廊间对象
        dir: 延伸方向
    
    返回:
        list: 被修改的廊间对象列表，或None
    """
    bData:acaData = loggiaNew.ACA_data
    
    # 遍历查找相邻转角
    comboObj = utils.getComboRoot(loggiaNew)
    loggiaCorner = None
    for loggiaObj in comboObj.children:
        # 跳过新建的廊间
        if loggiaObj == loggiaNew: continue

        # 仅遍历转角
        if loggiaObj.ACA_data.combo_type != con.COMBO_LOGGIA_CORNER:
            continue

        # 计算廊间与转角的距离，判断是否相邻
        # 只取3位小数，否则无法比较
        loggiaLoc = utils.round_vector(loggiaObj.location)
        newLoggiaLoc = utils.round_vector(loggiaNew.location)
        # 判断新廊间与转角是否接近（面阔/2+进深/2）
        distance = utils.getVectorDistance(loggiaLoc,newLoggiaLoc)
        roomdis = bData.x_total/2 + bData.y_total/2
        if abs(distance - roomdis) < 0.001:
            loggiaCorner = loggiaObj
            break
    
    # 未找到相邻转角，退出
    if loggiaCorner is None: return

    # 检查廊间和转角是否已经连接
    cornerData:acaData = loggiaCorner.ACA_data
    for linkLoggia in cornerData.combo_children:
        if linkLoggia.id == bData.aca_id:
            return None

    # 计算转角方向
    # 转角丁字或十字屋顶更新
    # 一字廊间撞转角
    if dir in ('N','S','W','E'):
        dirNext = dir
    # L廊间撞转角时，根据旋转角度调整方向
    if loggiaCorner.rotation_euler.z == 0:
        if dir in ('NW','SW'): dirNext = 'W'
        if dir in ('NE','SE'): dirNext = 'E'
    else:
        if dir in ('NW','NE'): dirNext = 'N'
        if dir in ('SW','SE'): dirNext = 'S'
    loggiaCorner = __update_loggia_corner(
        loggiaCorner = loggiaCorner,
        dir = dirNext
    )

    # 调用buildingSplice进行延伸拼接（裁剪新廊间）
    buildingSplice.addSplice(
        fromBuilding=loggiaCorner,
        toBuilding=loggiaNew,
        spliceType='extend',
    )

    # 尝试与转角每个相连廊间做裁剪
    # 有的能裁剪到，有的不需要裁剪
    cornerData:acaData = loggiaCorner.ACA_data
    linkLoggiaList = cornerData.combo_children
    for linkLoggia in linkLoggiaList:
        loggiaLink = utils.getObjByID(linkLoggia.id)
        buildingSplice.addSplice(
            fromBuilding= loggiaLink,
            toBuilding= loggiaNew,
            spliceType='corner'
        )
    
    # 追加转角的相邻标识
    loggiaNew.ACA_data['loggia_sign'] += '/' + dirNext
    if dirNext == 'N': dirNextR = 'S'
    if dirNext == 'S': dirNextR = 'N'
    if dirNext == 'W': dirNextR = 'E'
    if dirNext == 'E': dirNextR = 'W'
    loggiaCorner.ACA_data['loggia_sign'] += '/' + dirNextR

    # 标识转角与廊间的关联，以便在做T形或X形交叉时找回参考廊间
    cornerData:acaData = loggiaCorner.ACA_data
    # 新廊间ID
    childID = cornerData.combo_children.add()
    childID.id = loggiaNew.ACA_data.aca_id

    # print("廊间与分支的闭合")
    return [loggiaNew, loggiaCorner]

# 尝试连接开放的转角
def __connect_open_corner(loggiaNew:bpy.types.Object,
                            dir):
    """
    开放转角的连接
    
    当新廊间与现有廊间对角相邻且中间没有转角时，
    自动创建L形转角并连接两个廊间
    
    参数:
        loggiaNew: 新建的廊间对象
        dir: 延伸方向
    
    返回:
        list: 被修改的廊间对象列表，或None
    """
    bData:acaData = loggiaNew.ACA_data
    
    # 1、遍历查找对角相邻的开放廊间loggiaOpen -----------------------
    comboObj = utils.getComboRoot(loggiaNew)
    loggiaOpen = None
    for loggiaObj in comboObj.children:
        # 跳过新建的廊间
        if loggiaObj == loggiaNew: continue
        # 仅遍历廊间
        if loggiaObj.ACA_data.combo_type != con.COMBO_LOGGIA:
            continue
        
        # 计算廊间距离，判断是否对角相邻
        # 只取3位小数，否则无法比较
        loggiaLoc = utils.round_vector(loggiaObj.location)
        newLoggiaLoc = utils.round_vector(loggiaNew.location)

        # 判断新廊间与转角是否接近（面阔/2+进深/2）
        distance = utils.getVectorDistance(loggiaLoc,newLoggiaLoc)
        roomdis = (bData.x_total/2 + bData.y_total/2)*1.414
        if abs(distance - roomdis) < 0.001:
            # 检查相邻廊间之间是否已经存在转角
            hasCorner = False
            for cornerObj in comboObj.children:
                if cornerObj.ACA_data.combo_type != con.COMBO_LOGGIA_CORNER:
                    continue # 只检查转角，其他跳过
                if (abs(cornerObj.location.x - loggiaObj.location.x) < 0.001
                    and abs(cornerObj.location.y - loggiaNew.location.y) < 0.001
                    ):
                    # 一侧有转角，跳过
                    hasCorner = True
                    break
                if (abs(cornerObj.location.y - loggiaObj.location.y) < 0.001
                    and abs(cornerObj.location.x - loggiaNew.location.x) < 0.001
                    ):
                    # 一侧有转角，跳过
                    hasCorner = True
                    break
            
            # 如果未找到相连的转角，记录需闭合廊间
            if not hasCorner:
                loggiaOpen = loggiaObj
                break # 命中退出循环

    # 未找到对角相邻的开放廊间，退出
    if loggiaOpen is None: return
    # print("找到待闭合转角，廊间名称为：" + LoggiaOpenCorner.name)

    # 2、做新的转角回廊，连接开放回廊 -----------------------
    # 计算新转角的方向
    dirNext = None
    if loggiaLoc.x > newLoggiaLoc.x and loggiaLoc.y > newLoggiaLoc.y:
        dirNext = 'NE'
    if loggiaLoc.x > newLoggiaLoc.x and loggiaLoc.y < newLoggiaLoc.y:
        dirNext = 'SE'
    if loggiaLoc.x < newLoggiaLoc.x and loggiaLoc.y < newLoggiaLoc.y:
        dirNext = 'SW'
    if loggiaLoc.x < newLoggiaLoc.x and loggiaLoc.y > newLoggiaLoc.y:
        dirNext = 'NW'

    # 计算有效方向索引
    effectiveIndexNext = __getEffectiveIndex(loggiaNew, dirNext, 'corner')

    # 调用buildingSplice创建L形转角loggiaCornerNext
    loggiaCornerNext = __add_loggia_corner(
        loggiaBase = loggiaNew,
        dir = dirNext,
        effectiveIndex = effectiveIndexNext,
    )

    # 3、回廊裁剪 ------------------------
    # 新回廊与开放回廊的悬山出檐裁剪
    buildingSplice.addSplice(
        fromBuilding=loggiaNew,
        toBuilding=loggiaOpen,
        spliceType='extend',
    )

    # 新回廊与开放回廊的45度交叉裁剪
    buildingSplice.addSplice(
        fromBuilding=loggiaNew,
        toBuilding=loggiaOpen,
        spliceType='corner',
    )
    
    # 4、标注廊间方向 -----------------------
    __signLoggiaNew(loggiaNew,loggiaOpen,dirNext)
    __signLoggiaBase(loggiaNew, dirNext)

    # 标识转角与廊间的关联，以便在做T形或X形交叉时找回参考廊间
    __signLoggiaCorner(loggiaCornerNext,
                        loggiaNew,
                        loggiaOpen,
                        EXTEND_TYPE.CORNER, # 默认为L转角，在非常复杂的情况下，也可能是T，X
                        dirNext)

    # print("廊间到转角的闭合")
    return [loggiaNew, loggiaOpen, loggiaCornerNext]

# 设置回廊的螭吻显示状态
def __setLoggiaChiwen(loggiaObj:bpy.types.Object,dir:str):
    loggia,bData,oData = utils.getRoot(loggiaObj)

    # 如果不是庑殿、歇山、硬山、悬山，则不涉及螭吻的设置
    if bData.roof_style not in (con.ROOF_WUDIAN,
                         con.ROOF_XIESHAN,
                         con.ROOF_XUANSHAN,
                         con.ROOF_YINGSHAN):
        return

    # 根据回廊可扩展性，决定螭吻的显示
    zRot = loggia.rotation_euler.z
    if (abs(zRot - math.radians(0)) < 0.001
        or abs(zRot - math.radians(180)) < 0.001):
        isWE = True
    else:
        isWE = False
    extSign = bData.loggia_sign
    chiwenPos = ''
    # 初始未延伸的回廊
    if extSign == '':
        if dir=='E':
            chiwenPos = 'L'
        # 初始右端
        elif dir=='W':
            chiwenPos = 'R'
    # 转角不做螭吻
    elif bData.combo_type == con.COMBO_LOGGIA_CORNER:
        chiwenPos = ''
    # 已延伸的回廊
    else:
        # 东西方向
        if isWE:
            # 中段不做螭吻
            if ('E' in extSign) and ('W' in extSign):
                chiwenPos = ''
            # 东端做右螭吻
            elif 'W' in extSign:
                chiwenPos = 'R'
            # 西端做左螭吻
            elif 'E' in extSign:
                chiwenPos = 'L'
        # 南北方向
        else:
            # 中段不做螭吻
            if ('N' in extSign) and ('S' in extSign):
                chiwenPos = ''
            # 北端做右螭吻
            elif 'S' in extSign:
                chiwenPos = 'R'
            # 南端做左螭吻
            elif 'N' in extSign:
                chiwenPos = 'L'
    
    # 获取螭吻
    chiwenObj = utils.getAcaChild(
        loggia,con.ACA_TYPE_CHIWEN
    )
    if chiwenObj is None:
        # 未找到螭吻，退出
        return

    # 如果无需螭吻
    if chiwenPos == '':
        # 仅隐藏，供后续廊间参考
        utils.hideObj(chiwenObj)
    else:
        # 替换新螭吻，不管原来螭吻是否做了镜像
        from ..data import ACA_data_template as tmpData
        aData:tmpData = bpy.context.scene.ACA_temp
        tileRootObj = utils.getAcaChild(
            loggia,con.ACA_TYPE_TILE_ROOT
        )
        chiwenNewObj = utils.copyObject(
            sourceObj=aData.chiwen_source,
            name=_('螭吻'),
            location=chiwenObj.location,
            scale=chiwenObj.scale,
            rotation=chiwenObj.rotation_euler,
            parentObj=tileRootObj,
            singleUser=True)
        chiwenNewObj.ACA_data['aca_type'] = con.ACA_TYPE_CHIWEN
        chiwenNewObj.users_collection[0].objects.unlink(chiwenNewObj)
        chiwenObj.users_collection[0].objects.link(chiwenNewObj)
        from .. import texture as mat
        mat.setGlazeStyle(chiwenNewObj,resetUV=False)

        if chiwenPos == 'L':
            # 保持原位
            chiwenNewObj.location.x = - abs(chiwenObj.location.x)
            chiwenNewObj.scale.x = abs(chiwenObj.scale.x)
        elif chiwenPos == 'R':
            # 放到右边
            chiwenNewObj.location.x = abs(chiwenObj.location.x)
            chiwenNewObj.scale.x = - abs(chiwenObj.scale.x)
        
        # 删除原螭吻
        utils.delObject(chiwenObj)

# 标识原廊间的相邻廊间，以便panel上禁用不合理的延伸方向   
def __signLoggiaBase(loggiaBase:bpy.types.Object,
                     dir):
    bData:acaData = loggiaBase.ACA_data
    
    # 标记直线延伸的方向
    if dir in ('E','W','N','S'):
        if dir not in bData.loggia_sign:
            bData.loggia_sign += '/' + dir
    
    # 标记转角延伸的方向
    else:
        # 原始廊间是横版，还是竖版？
        zRot = loggiaBase.rotation_euler.z
        if (abs(zRot - math.radians(0)) < 0.001
            or abs(zRot - math.radians(180)) < 0.001):
            isWE = True
        else:
            isWE = False

        # 横版廊间
        if isWE:
            # 横向延伸
            if dir in ('NE','SE'):
                bData.loggia_sign += '/E' 
            if dir in ('NW','SW'):
                bData.loggia_sign += '/W' 
        # 竖版廊间
        else:
            # 竖向延伸
            if dir in ('NE','NW'):
                bData.loggia_sign += '/N' 
            if dir in ('SE','SW'):
                bData.loggia_sign += '/S' 

    return

# 标识原廊间的相邻廊间，以便panel上禁用不合理的延伸方向   
def __signLoggiaNew(loggiaBase:bpy.types.Object,
                     loggiaNew:bpy.types.Object,
                     dir):
    mData:acaData = loggiaNew.ACA_data
    
    # 标记直线延伸的方向
    if dir in ('E','W','N','S'):
        # 新廊间记录相反方向
        if dir == 'E':
            mData.loggia_sign = '/W'
        if dir == 'W':
            mData.loggia_sign = '/E'
        if dir == 'N':
            mData.loggia_sign = '/S'
        if dir == 'S':
            mData.loggia_sign = '/N'
    
    # 标记转角延伸的方向
    else:
        # 原始廊间是横版，还是竖版？
        zRot = loggiaBase.rotation_euler.z
        if (abs(zRot - math.radians(0)) < 0.001
            or abs(zRot - math.radians(180)) < 0.001):
            isWE = True
        else:
            isWE = False

        # 横版廊间
        if isWE:
            # 新廊间取转角后的反方向
            if dir in ('NE','NW'):
                mData.loggia_sign += '/S'
            if dir in ('SE','SW'):
                mData.loggia_sign += '/N'
        # 竖版廊间
        else:
            # 新廊间取转角后的反方向
            if dir in ('NE','SE'):
                mData.loggia_sign += '/W'
            if dir in ('SW','NW'):
                mData.loggia_sign += '/E'

    return

# 标识转角廊间的相邻廊间，以便在做T形或X形交叉时找回参考廊间
def __signLoggiaCorner(loggiaCorner:bpy.types.Object,
                       loggiaBase:bpy.types.Object,
                       loggiaNew:bpy.types.Object,
                       extendType,
                       dir):
    # 一字延伸不涉及转角廊间标注
    if extendType == EXTEND_TYPE.LINE:
        return
    
    cornerData:acaData = loggiaCorner.ACA_data

    # 1、标注相邻廊间方向 --------------------------
    # 原始廊间是横版，还是竖版？
    zRot = loggiaBase.rotation_euler.z
    if (abs(zRot - math.radians(0)) < 0.001
        or abs(zRot - math.radians(180)) < 0.001):
        isWE = True
    else:
        isWE = False
    if isWE: # 水平方向，颠倒东西向
        if dir == 'NE':sign = '/N/W'
        if dir == 'NW':sign = '/N/E'
        if dir == 'SE':sign = '/S/W'
        if dir == 'SW':sign = '/S/E'
    else: # 垂直方向，颠倒南北向
        if dir == 'NE':sign = '/S/E'
        if dir == 'NW':sign = '/S/W'
        if dir == 'SE':sign = '/N/E'
        if dir == 'SW':sign = '/N/W'
    # 分支延伸
    if dir in ('E','W','N','S'):
        sign = cornerData.loggia_sign + '/' + dir
    cornerData['loggia_sign'] = sign

    # 2、记录相邻廊间ID --------------------------
    # 老廊间关联转角(仅需在L转角记录一次)
    if extendType == EXTEND_TYPE.CORNER:
        childID = cornerData.combo_children.add()
        childID.id = loggiaBase.ACA_data.aca_id

    # 新廊间关联到转角(L转角、T转角、X转角都会记录)
    childID = cornerData.combo_children.add()
    childID.id = loggiaNew.ACA_data.aca_id

    return

# 判断廊间的延伸类型
def __getExtendType(loggia:bpy.types.Object,
                    dir):
    # 判断廊间的延伸类型：
    # I：一字延伸
    # L：转角延伸
    # T：分支延伸
    # X：十字延伸
    extendType = None

    bData:acaData = loggia.ACA_data

    # 延伸廊间本身是否是转角廊间
    if bData.combo_type != con.COMBO_LOGGIA_CORNER:
        # 一字延伸
        if dir in ('N','S','W','E'):
            extendType = EXTEND_TYPE.LINE

        # L转角延伸
        elif dir in ('NW','NE','SW','SE'):
            extendType = EXTEND_TYPE.CORNER

    # 基于转角廊间，判断是T分支还是X十字
    else:
        # 转角链接的廊间数量
        linkCount = len(bData.combo_children)

        # 原有2间，从转角变T分支
        if linkCount == 2:
            extendType = EXTEND_TYPE.BRANCH

        # 原有3间，从分支变X十字
        elif linkCount == 3:
            extendType = EXTEND_TYPE.CROSS

    return extendType
