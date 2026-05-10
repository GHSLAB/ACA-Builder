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

    # 控制螭吻显示
    __setLoggiaChiwen(loggiaBase,dir)

    # 2、添加L转角，或更新T转角/X转角 ---------------------------
    # L形转角
    if extendType == EXTEND_TYPE.CORNER: 
        # 添加转角回廊
        loggiaCorner = __add_loggia_corner(
            loggiaBase = loggiaBase,
            dir = dir,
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
    LoggiaNew = __add_loggia_extend(
        loggiaBase = loggiaBase,
        loggiaCorner = loggiaCorner,
        extendType = extendType,
        dir = dir,
    )

    # 4、转角结果的记录和标注 -------------------
    # 标识原廊间和新廊间，以便panel上禁用不合理的延伸方向
    __signLoggia(loggiaBase,LoggiaNew, dir)

    # 标识转角与廊间的关联，以便在做T形或X形交叉时找回参考廊间
    if loggiaCorner is not None:
        __signLoggiaCorner(loggiaCorner,
                            loggiaBase,
                            LoggiaNew,
                            extendType)

    # 5、转角闭合判断 ----------------------------- 
    isConnected = False
    # 尝试闭合廊间与廊间的碰撞
    # 可能是在一字延伸时触发
    # 也可能是经过转角时触发
    isConnected = __connect_loggia_loggia(LoggiaNew,dir)

    # 尝试闭合转角处的碰撞
    # 可能时从转角延伸到廊间，
    # 也可能时一字延伸碰撞到廊间
    if not isConnected:
        # 如果廊间已经闭合过，则不再触发转角闭合，避免修改了原来的转角
        __connect_loggia_corner(LoggiaNew,dir)

    # 尝试闭合开放的转角
    __connect_open_corner(LoggiaNew,dir)
    
    # 6、完成 -----------------------
    # 聚焦在新的回廊
    utils.focusObj(LoggiaNew)

    return {'FINISHED'}

# 生成回廊转角
def __add_loggia_corner(loggiaBase:bpy.types.Object,
                  dir):
    # 1、准备 ----------------------------------
    # 开启进度条
    global isFinished,progress
    isFinished = False
    progress = 0

    # 参考廊间
    Loggia = loggiaBase
    bData:acaData = Loggia.ACA_data
    dk = bData.DK   

    # 原始廊间是横版，还是竖版？
    zRot = Loggia.rotation_euler.z
    if (abs(zRot - math.radians(0)) < 0.001
        or abs(zRot - math.radians(180)) < 0.001):
        isWE = True
    else:
        isWE = False
    
    # 2、创建回廊转角对象 ---------------------
    comboObj = utils.getComboRoot(loggiaBase)
    # 回廊转角根节点
    LoggiaCorner = buildFloor.__addBuildingRoot(
            _('回廊转角')
            ,comboObj=comboObj # 传入combo对象做为父对象
        )
    # 从回廊同步设置
    from ..postproc import buildingCombo
    buildingCombo.syncData(
        fromBuilding=Loggia,
        toBuilding=LoggiaCorner,
    )
    # 重新设置柱网，并打标识
    cornerData:acaData = LoggiaCorner.ACA_data
    cornerData['combo_type'] = con.COMBO_LOGGIA_CORNER
    cornerData['x_rooms'] = 1
    cornerData['x_1'] = cornerData.y_1
    cornerData['y_rooms'] = 1
    # 标注相邻廊间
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
    cornerData['loggia_sign'] = sign

    # 3、位移 ----------------------------
    offset_corner = bData.x_total/2 + bData.y_total/2
    # 横版，在廊间左右做转角
    if isWE:
        if dir in ('NE','SE'):
            offset_v = Vector((offset_corner,0,0))
        else:
            offset_v = Vector((-offset_corner,0,0))
    # 竖版，在廊间上下做转角
    else:
        if dir in ('NW','NE'):
            offset_v = Vector((0,offset_corner,0))
        else:
            offset_v = Vector((0,-offset_corner,0))
    LoggiaCorner.location = Loggia.location + offset_v 

    # 4、生成转角 ----------------------------
    buildFloor.buildFloor(LoggiaCorner)
    # 锁定在转角目录中
    utils.focusCollByObj(LoggiaCorner)

    # 5、屋顶控制 ----------------------------
    # 5.1、裁剪位置
    eaveExt = con.YANCHUAN_EX*dk + con.FLYRAFTER_EX*dk
    if bData.use_dg:
        eaveExt += bData.dg_extend
    eaveExt += con.SPLICE_DEPTH_EXT_DK*dk/2

    offset = eaveExt/2
    buildingH = (bData.platform_height+bData.pillar_height)
    if bData.use_dg:
        buildingH += bData.dg_height
    buildingH += bData.y_total / 2
    buildingH += con.SPLICE_HEIGHT_EXT_DK*dk # 保险高度
    boolCenter = Vector((offset,offset,buildingH/2))
    # 做东南角SE
    if ((isWE and dir == 'NE') # 横版向东北
        or (not isWE and dir == 'SW') # 竖版向西南
        ): 
        boolCenter *= Vector((1,-1,1))
        use_axis=(True,False,False)
        use_bisect=(True,False,False)
        use_flip=(True,False,False)
    # 做东北角NE
    if ((isWE and dir == 'SE') # 横版向东南
        or (not isWE and dir == 'NW') # 竖版向西南
        ): 
        boolCenter *= Vector((1,1,1))
        use_axis=(False,True,False)
        use_bisect=(False,True,False)
        use_flip=(False,False,False)
    # 做西北角NW
    if ((isWE and dir == 'SW') # 横版向东南
        or (not isWE and dir == 'NE') # 竖版向西南
        ): 
        boolCenter *= Vector((-1,1,1))
        use_axis=(True,False,False)
        use_bisect=(True,False,False)
        use_flip=(False,False,False)
    # 做西南角SW
    if ((isWE and dir == 'NW') # 横版向东南
        or (not isWE and dir == 'SE') # 竖版向西南
        ): 
        boolCenter *= Vector((-1,-1,1))
        use_axis=(False,True,False)
        use_bisect=(False,True,False)
        use_flip=(False,True,False)

    # 5.2、转角裁剪 --------------------------------------
    # 260409 务必在做45度镜像前做裁剪，以免产生水密问题
    dim = (cornerData.x_total + eaveExt,
            cornerData.y_total + eaveExt,
            buildingH
    )
    boolCube = utils.addCube(
        name=_("转角裁剪") + con.BOOL_SUFFIX,
        location=boolCenter,
        dimension=dim,
        parent=LoggiaCorner,
    )
    utils.hideObjFace(boolCube)
    utils.hideObj(boolCube)
    # 直接对子对象应用布尔修改器
    allChildren = utils.getChildrenHierarchy(LoggiaCorner)
    for obj in allChildren:
        # 跳过bool对象
        if con.BOOL_SUFFIX  in obj.name : continue
        utils.addModifierBoolean(
            name=con.POSTPROC_SPLICE + '.Corner-Cut',
            object=obj,
            boolObj=boolCube,
            operation='INTERSECT',
        )

    # 5.3、45度镜像 ------------------------------------------
    diagnalObj = utils.addEmpty(
        name = _('45度镜像') + con.BOOL_SUFFIX,
        parent = LoggiaCorner,
        rotation=(0,0,math.radians(45)),
        location=(0,0,0)
    )
    utils.hideObj(diagnalObj)
    for obj in allChildren:
        # 跳过bool对象
        if con.BOOL_SUFFIX  in obj.name : continue
        utils.addModifierMirror(
            object= obj,
            mirrorObj=diagnalObj,
            use_axis=use_axis,
            use_bisect=use_bisect,
            use_flip=use_flip,
            use_merge=True,
            name='45-Axis'
        )
    
    # 更新边框
    fitBoundBox(LoggiaCorner)

    # 关闭进度条
    isFinished = True

    return LoggiaCorner

# 更新转角
# 用于在转角上做丁字或十字交叉
def __update_loggia_corner(loggiaCorner:bpy.types.Object,
                  dir=''):
    bData:acaData = loggiaCorner.ACA_data
    dk = bData.DK
    buildingH = (bData.platform_height+bData.pillar_height)
    if bData.use_dg:
        buildingH += bData.dg_height
    buildingH += bData.y_total / 2
    buildingH += con.SPLICE_HEIGHT_EXT_DK*dk # 保险高度
    buildingEave = 20*dk # 悬山出际
    
    # 转角链接的廊间数量
    linkCount = len(bData.combo_children)

    # 锁定在转角目录中
    utils.focusCollByObj(loggiaCorner)

    # 做丁字交叉
    if linkCount == 2:
        # 1、判断丁字方向tdir ------------------
        # 已有的2个廊间，加上将要做的第3的廊间，推断丁字方向
        cornerLinked = bData.loggia_sign + '/' + dir
        # 丁字方向，丁头顶不出头的方向
        tdir = ''
        if 'N' not in cornerLinked:
            tdir = 'N'
            tdim = Vector((0,1,0))
            tloc = Vector((0,1,0))
        elif 'S' not in cornerLinked:
            tdir = 'S'
            tdim = Vector((0,1,0))
            tloc = Vector((0,-1,0))
        elif 'W' not in cornerLinked:
            tdir = 'W'
            tdim = Vector((1,0,0))
            tloc = Vector((-1,0,0))
        elif 'E' not in cornerLinked:
            tdir = 'E'
            tdim = Vector((1,0,0))
            tloc = Vector((1,0,0))
        
        # 2、转角屋调整 -------------------
        allChildren = utils.getChildrenHierarchy(loggiaCorner)
        # 根据丁字转角的方向旋转
        # 这里只能旋转各个层的根节点，不能旋转建筑根节点
        # 因为修改器的bool object都绑在了建筑根节点下
        if tdir in ('W','E'):
            for layer in loggiaCorner.children:
                if con.BOOL_SUFFIX in layer.name:  continue
                layer.rotation_euler.z = math.radians(90)
        # 调整旧的修改器
        for cornerObj in allChildren:
            # 跳过布尔对象
            if con.BOOL_SUFFIX in cornerObj.name:  continue

            # 2.1、禁用45度对称 -------------------------------
            # 禁用45度镜像，以便后续如果做十字交叉时恢复
            mod = cornerObj.modifiers.get('45-Axis')
            mod.show_viewport = False
            mod.show_render = False

            # 2.2、调整转角Corner-Cut裁剪框尺寸 -------------------
            # 默认出檐尺寸
            eaveExt = con.YANCHUAN_EX*dk + con.FLYRAFTER_EX*dk
            if bData.use_dg:
                eaveExt += bData.dg_extend
            eaveExt += con.SPLICE_DEPTH_EXT_DK*dk/2

            # 不出檐尺寸
            # 根据丁字头的出檐调整新大小
            dimAdj = Vector((eaveExt,
                            eaveExt,
                            0)) * tdim
            dim = Vector((bData.x_total,
                        bData.x_total,
                        buildingH)) + dimAdj
            
            # 根据丁字头的出檐调整新位置
            locAdj = Vector((eaveExt/2,
                            eaveExt/2,
                            0)) * tloc
            loc = Vector((0,
                        0,
                        buildingH/2)) + locAdj
            
            # 调整“转角裁剪.bool”的大小和位置
            mod = cornerObj.modifiers.get(con.POSTPROC_SPLICE+'.Corner-Cut')
            cornerBoolCube:bpy.types.Object = mod.object
            cornerBoolCube.dimensions = dim
            cornerBoolCube.location = loc

        # 3、复制转角屋，以便拼接丁字转角 ----------------------------------
        # 应该在转角屋禁用45度对称后复制
        # 应该在转角屋裁剪之前复制，以免复制到转角屋的裁剪修改器
        cornerColl = loggiaCorner.users_collection[0]
        cornerCopyColl = utils.copyCollection(
            src_coll_name=cornerColl.name,
            new_coll_name=cornerColl.name + '.' + _('丁字转角'))
        cornerCopy = cornerCopyColl.objects[0]
        # 旋转并交叉
        cornerCopy.rotation_euler.z += math.radians(90)

        # 1.2、生成丁字裁剪T-Cut       
        size = (bData.y_total + buildingEave) * 1.414
        center = size * 1.414/2
        dim = (size,size,buildingH)
        locAdj = Vector((-center,-center,0)) * tloc
        loc = Vector((0,0,buildingH/2)) + locAdj
        # 添加裁剪
        boolCube = utils.addCube(
            name=_('丁字裁剪') + con.BOOL_SUFFIX,
            location=loc,
            dimension=dim,
            parent=loggiaCorner,
            rotation=(0,0,math.radians(45))
        )
        utils.hideObjFace(boolCube)
        utils.hideObj(boolCube)

        # 4、转角屋裁剪T-Cut -------------------
        allChildren = utils.getChildrenHierarchy(loggiaCorner)
        # 逐层处理转角
        for cornerObj in allChildren:
            # 跳过布尔对象
            if con.BOOL_SUFFIX in cornerObj.name:
                continue
            # 添加裁剪
            utils.addModifierBoolean(
                name=con.POSTPROC_SPLICE + '.T-Cut',
                object=cornerObj,
                boolObj=boolCube,
                operation='DIFFERENCE',
            )

        # 5、丁字拼接屋裁剪T-Cut --------------------------
        allCopyChildren = utils.getChildrenHierarchy(cornerCopy)
        for cornerCopyObj in allCopyChildren:
            # 跳过布尔对象
            if con.BOOL_SUFFIX in cornerCopyObj.name: 
                continue
            # 添加裁剪
            utils.addModifierBoolean(
                name=con.POSTPROC_SPLICE + '.T-Cut',
                object=cornerCopyObj,
                boolObj=boolCube,
                operation='INTERSECT',
            )
        fitBoundBox(cornerCopy)

    # 做十字交叉
    if linkCount ==3:
        # 找到转角屋的所有子对象(多个分层)
        cornerObjs = []
        # 删除丁字复制的转角屋
        for obj in loggiaCorner.children:
            if con.BOOL_SUFFIX  in obj.name : 
                if _('丁字裁剪') in obj.name:
                    # 删除丁字裁剪
                    utils.delObject(obj)
                    continue
                else:
                    # 保留其他bool对象
                    continue
            if _('丁字转角') in obj.name:
                # 删除丁字转角
                utils.delObject(obj)
        # 获取所有MESH子对象
        allChildren = utils.getChildrenHierarchy(loggiaCorner)
        for obj in allChildren:
            if con.BOOL_SUFFIX not in obj.name:
                cornerObjs.append(obj)
        if cornerObjs == []:
            raise Exception(_("无法找到转角对象"))
        
        # 逐层处理转角
        for cornerObj in cornerObjs: 
            # 删除丁字裁剪
            mod = cornerObj.modifiers.get(
                con.POSTPROC_SPLICE + '.T-Cut')
            cornerObj.modifiers.remove(mod)

            # 恢复旋转（不同的旋转，45度镜像的效果不同）
            cornerObj.rotation_euler.z = 0

            # 调整转角裁剪
            dim = Vector((bData.x_total,bData.x_total,buildingH))
            loc = Vector((0,0,buildingH/2))
            mod = cornerObj.modifiers.get(
                con.POSTPROC_SPLICE + '.Corner-Cut')
            cornerBoolCube:bpy.types.Object = mod.object
            cornerBoolCube.dimensions = dim
            cornerBoolCube.location = loc

            # 重新启用45度对称
            mod:bpy.types.MirrorModifier = \
                cornerObj.modifiers.get('45-Axis')
            mod.show_viewport = True
            mod.show_render = True
            mod.use_axis = (True,True,False)
            mod.use_bisect_axis = (True,True,False)
            mod.use_bisect_flip_axis = (True,False,False)

    return loggiaCorner

# 向指定方向延伸一个廊间
def __add_loggia_extend(loggiaBase:bpy.types.Object,
                        loggiaCorner:bpy.types.Object,
                        extendType, # 延伸类型：I,L,T,X
                        dir, # 延伸方向：N,S,W,E
                        ):
    bData:acaData = loggiaBase.ACA_data

    # 1、基于原廊间复制 --------------------------------
    loggiaColl = loggiaBase.users_collection[0]
    loggiaNewColl = utils.copyCollection(
        loggiaColl.name,loggiaColl.name)
    loggiaNew:bpy.types.Object = loggiaNewColl.objects[0]

    # 数据初始化
    mData:acaData = loggiaNew.ACA_data
    mData['aca_id'] = utils.generateID()

    # 清除复制后的拼接修改器
    buildingSplice.clearSpliceModifiers(loggiaNew)

    # 控制螭吻显示
    __setLoggiaChiwen(loggiaNew,dir)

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
        zRot = loggiaBase.rotation_euler.z
        # 原廊间横版，转角后为竖版
        if (abs(zRot - math.radians(0)) < 0.001
            or abs(zRot - math.radians(180)) < 0.001):
            loggiaNew.rotation_euler.z = math.radians(90)
        # 原廊间竖版，转角后为横板
        else:
            loggiaNew.rotation_euler.z = 0
    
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

    # 5、适配新的回廊边框
    fitBoundBox(loggiaNew)

    return loggiaNew

# 转角处相邻廊间的屋顶裁剪
def __add_loggia_intersection(fromLoggia:bpy.types.Object,
                              toLoggia:bpy.types.Object,
                              cornerLoggia:bpy.types.Object,):
    Loggia = fromLoggia
    LoggiaNew = toLoggia
    LoggiaCorner = cornerLoggia

    bData:acaData = Loggia.ACA_data
    # L转角的两个廊间裁剪
    if bData.combo_type == con.COMBO_LOGGIA:
        buildingSplice.__unionCrossL(
            fromBuilding= Loggia,
            toBuilding= LoggiaNew,
        )
    # T转角裁剪
    if bData.combo_type == con.COMBO_LOGGIA_CORNER:
        cornerData:acaData = LoggiaCorner.ACA_data
        linkLoggiaList = cornerData.combo_children
        # 与转角每个相连廊间做裁剪
        for linkLoggia in linkLoggiaList:
            Loggia = utils.getObjByID(linkLoggia.id)
            buildingSplice.__unionCrossL(
                fromBuilding= Loggia,
                toBuilding= LoggiaNew,
            )

    return 

# 原廊间的裁剪
def __cut_base_loggia(baseLoggia:bpy.types.Object,
                      dir):
    Loggia = baseLoggia
    bData:acaData = Loggia.ACA_data
    dk = bData.DK

    # 裁剪高度
    buildingH = (bData.platform_height+bData.pillar_height)
    if bData.use_dg:
        buildingH += bData.dg_height
    buildingH += bData.y_total / 2
    buildingH += con.SPLICE_HEIGHT_EXT_DK*dk # 保险高度

    # 裁剪宽度
    buildingEave = 20*dk # 悬山出际

    # 裁剪深度
    buildingDepth = bData.y_total
    # 加前后出檐
    buildingDepth += (con.YANCHUAN_EX*dk + con.FLYRAFTER_EX*dk)*2
    # 加斗栱出檐
    if bData.use_dg:
        buildingDepth += bData.dg_extend * 2
    # 加保留宽度(防止裁剪到瓦作)
    buildingDepth += con.SPLICE_DEPTH_EXT_DK*dk

    # 原始廊间是横版，还是竖版？
    zRot = Loggia.rotation_euler.z
    if (abs(zRot - math.radians(0)) < 0.001
        or abs(zRot - math.radians(180)) < 0.001):
        isWE = True
    else:
        isWE = False

    # 定位
    offset = buildingEave/2
    if isWE:
        if 'E' in dir:
            boolX = -offset
        else:
            boolX = offset
    else:
        if 'S' in dir:
            boolX = offset
        else:
            boolX = -offset
    boolCube = utils.addCube(
        name=_("出檐B裁剪") + con.BOOL_SUFFIX,
        location=Vector((boolX,0,buildingH/2)),
        dimension=(bData.x_total+buildingEave,
                buildingDepth,
                buildingH),
        parent=Loggia,
    )
    utils.hideObjFace(boolCube)
    utils.hideObj(boolCube)
    # 直接对子对象应用布尔修改器
    allChildren = utils.getChildrenHierarchy(Loggia)
    for obj in allChildren:
        # 跳过bool对象
        if con.BOOL_SUFFIX  in obj.name : continue
        utils.addModifierBoolean(
            name=con.POSTPROC_SPLICE + '.EaveB-Cut',
            object= obj,
            boolObj=boolCube,
            operation='INTERSECT'
        )
    return

# 转角闭合判断，做转角时连接廊间和廊间
def __connect_loggia_loggia(LoggiaNew:bpy.types.Object,dir):
    bData:acaData = LoggiaNew.ACA_data

    # 一字廊间撞转角
    if dir == 'N': dir2 = 'S'
    if dir == 'S': dir2 = 'N'
    if dir == 'W': dir2 = 'E'
    if dir == 'E': dir2 = 'W'
    # L廊间撞转角
    if LoggiaNew.rotation_euler.z == 0:
        if dir in ('NW','SW'): 
            dir = 'W'
            dir2 = 'E'
        if dir in ('NE','SE'): 
            dir = 'E'
            dir2 = 'W'
    else:
        if dir in ('NW','NE'): 
            dir = 'N'
            dir2 = 'S'
        if dir in ('SW','SE'): 
            dir = 'S'
            dir2 = 'N'

    # 找到根目录
    RootColl:bpy.types.Collection = \
        bpy.context.scene.collection.children[con.COLL_NAME_ROOT]
    connectObj = None
    # 遍历根目录下的每个建筑
    for loggiaObj in RootColl.objects:
        # 跳过新建的廊间
        if loggiaObj == LoggiaNew: continue

        # 仅遍历廊间
        if loggiaObj.ACA_data.combo_type != con.COMBO_LOGGIA:
            continue

        # 只取3位小数，否则无法比较
        loggiaLoc = utils.round_vector(loggiaObj.location)
        newLoggiaLoc = utils.round_vector(LoggiaNew.location)
        distance = utils.getVectorDistance(loggiaLoc,newLoggiaLoc)
        roomdis = bData.x_total
        # 判断新廊间与现有廊间是否接近（面阔宽度）
        if distance - roomdis < 0.001:
            # 判断该廊间是否为已连接的相邻廊间
            if dir == 'W':
                # 想左延伸时，相连廊间在右侧
                if loggiaLoc.x > newLoggiaLoc.x and loggiaLoc.y == newLoggiaLoc.y:
                    continue
            if dir == 'E':
                # 想右延伸时，相连廊间在左侧
                if loggiaLoc.x < newLoggiaLoc.x and loggiaLoc.y == newLoggiaLoc.y:
                    continue
            if dir == 'N':
                # 想上延伸时，相连廊间在下侧
                if loggiaLoc.y < newLoggiaLoc.y and loggiaLoc.x == newLoggiaLoc.x:
                    continue
            if dir == 'S':
                # 想下延伸时，相连廊间在上侧
                if loggiaLoc.y > newLoggiaLoc.y and loggiaLoc.x == newLoggiaLoc.x:
                    continue
            connectObj = loggiaObj
            break
    if connectObj is None: return
    # print("找到待闭合廊间：" + connectObj.name)

    # 廊间接头处裁剪
    __cut_base_loggia(LoggiaNew,dir)
    __cut_base_loggia(connectObj,dir2)
    
    # 新廊间继承重叠廊间的标识
    connected_sign = connectObj.ACA_data.loggia_sign
    new_sign =  LoggiaNew.ACA_data.loggia_sign

    LoggiaNew.ACA_data['loggia_sign'] += connected_sign
    connectObj.ACA_data['loggia_sign'] += new_sign

    # 重新处理螭吻的显示
    __setLoggiaChiwen(LoggiaNew,dir)
    __setLoggiaChiwen(connectObj,dir)

    # print("廊间与廊间的闭合")
    return True

# 延伸时，尝试连接廊间和转角
def __connect_loggia_corner(LoggiaNew:bpy.types.Object,
                            dir):
    bData:acaData = LoggiaNew.ACA_data
    
    # 找到根目录
    RootColl:bpy.types.Collection = \
        bpy.context.scene.collection.children[con.COLL_NAME_ROOT]
    LoggiaCorner = None
    # 遍历根目录下的每个建筑
    for loggiaObj in RootColl.objects:
        # 跳过新建的廊间
        if loggiaObj == LoggiaNew: continue

        # 仅遍历转角
        if loggiaObj.ACA_data.combo_type != con.COMBO_LOGGIA_CORNER:
            continue

        # 只取3位小数，否则无法比较
        loggiaLoc = utils.round_vector(loggiaObj.location)
        newLoggiaLoc = utils.round_vector(LoggiaNew.location)
        # 判断新廊间与转角是否接近（面阔/2+进深/2）
        distance = utils.getVectorDistance(loggiaLoc,newLoggiaLoc)
        roomdis = bData.x_total/2 + bData.y_total/2
        if abs(distance - roomdis) < 0.001:
            LoggiaCorner = loggiaObj
            break
    if LoggiaCorner is None: return

    # 如果廊间和转角已经连接，则无需后续处理
    cornerData:acaData = LoggiaCorner.ACA_data
    for linkLoggia in cornerData.combo_children:
        if linkLoggia.id == bData.aca_id:
            return None

    # 转角丁字或十字屋顶更新
    # 一字廊间撞转角
    if dir == 'N': dir2 = 'S'
    if dir == 'S': dir2 = 'N'
    if dir == 'W': dir2 = 'E'
    if dir == 'E': dir2 = 'W'
    # L廊间撞转角
    if LoggiaCorner.rotation_euler.z == 0:
        if dir in ('NW','SW'): dir2 = 'W'
        if dir in ('NE','SE'): dir2 = 'E'
    else:
        if dir in ('NW','NE'): dir2 = 'N'
        if dir in ('SW','SE'): dir2 = 'S'
    LoggiaCorner = __update_loggia_corner(
        baseLoggia = LoggiaCorner,
        dir = dir2
    )

    # 新廊间的更新
    __cut_base_loggia(LoggiaNew,dir)

    # 新廊间屋顶碰撞
    __add_loggia_intersection(
            fromLoggia = LoggiaCorner,
            toLoggia = LoggiaNew,
            cornerLoggia = LoggiaCorner,
        )
    
    # 追加转角的相邻标识
    LoggiaCorner.ACA_data['loggia_sign'] += '/' + dir2
    LoggiaNew.ACA_data['loggia_sign'] += '/' + dir

    # 标识转角与廊间的关联，以便在做T形或X形交叉时找回参考廊间
    cornerData:acaData = LoggiaCorner.ACA_data
    # 新廊间ID
    childID = cornerData.combo_children.add()
    childID.id = LoggiaNew.ACA_data.aca_id

    # print("廊间与转角的闭合")
    return LoggiaCorner

# 尝试连接开放的转角
def __connect_open_corner(LoggiaNew:bpy.types.Object,
                            dir):
    bData:acaData = LoggiaNew.ACA_data
    
    # 找到根目录
    RootColl:bpy.types.Collection = \
        bpy.context.scene.collection.children[con.COLL_NAME_ROOT]
    LoggiaOpenCorner = None
    # 遍历根目录下的每个建筑
    for loggiaObj in RootColl.objects:
        # 跳过新建的廊间
        if loggiaObj == LoggiaNew: continue
        # 仅遍历廊间
        if loggiaObj.ACA_data.combo_type != con.COMBO_LOGGIA:
            continue
        # 只取3位小数，否则无法比较
        loggiaLoc = utils.round_vector(loggiaObj.location)
        newLoggiaLoc = utils.round_vector(LoggiaNew.location)

        # 判断新廊间与转角是否接近（面阔/2+进深/2）
        distance = utils.getVectorDistance(loggiaLoc,newLoggiaLoc)
        roomdis = (bData.x_total/2 + bData.y_total/2)*1.414
        if abs(distance - roomdis) < 0.001:
            # 再进一步判断相邻廊间之间是否已经存在转角
            hasCorner = False
            for cornerObj in RootColl.objects:
                if cornerObj.ACA_data.combo_type != con.COMBO_LOGGIA_CORNER:
                    continue # 只检查转角，其他跳过
                if (cornerObj.location.x == loggiaObj.location.x
                    and cornerObj.location.y == LoggiaNew.location.y):
                    # 一侧有转角，跳过
                    hasCorner = True
                    break
                if (cornerObj.location.y == loggiaObj.location.y
                    and cornerObj.location.x == LoggiaNew.location.x):
                    # 一侧有转角，跳过
                    hasCorner = True
                    break
            
            # 如果未找到相连的转角，找到需闭合廊间
            if not hasCorner:
                LoggiaOpenCorner = loggiaObj
                break # 命中退出循环

    if LoggiaOpenCorner is None: return
    # print("找到待闭合转角，廊间名称为：" + LoggiaOpenCorner.name)

    dirNext = None
    if loggiaLoc.x > newLoggiaLoc.x and loggiaLoc.y > newLoggiaLoc.y:
        dirNext = 'NE'
    if loggiaLoc.x > newLoggiaLoc.x and loggiaLoc.y < newLoggiaLoc.y:
        dirNext = 'SE'
    if loggiaLoc.x < newLoggiaLoc.x and loggiaLoc.y < newLoggiaLoc.y:
        dirNext = 'SW'
    if loggiaLoc.x < newLoggiaLoc.x and loggiaLoc.y > newLoggiaLoc.y:
        dirNext = 'NW'

    # 做L形转角
    LoggiaCorner = __add_loggia_corner(
        baseLoggia = LoggiaNew,
        dir = dirNext,
    )

    # 闭合廊间的裁剪 ------------------------
    # 横版
    if LoggiaOpenCorner.rotation_euler.z == 0:
        if dirNext in ('NE','SE'):
            dirCut = 'W'
        if dirNext in ('NW','SW'):
            dirCut = 'E'
    else:
        if dirNext in ('NE','NW'):
            dirCut = 'S'
        if dirNext in ('SW','SE'):
            dirCut = 'N'
    __cut_base_loggia(LoggiaOpenCorner,dirCut)

    # 转角屋顶裁剪 ---------------------------
    __add_loggia_intersection(
            fromLoggia = LoggiaNew,
            toLoggia = LoggiaOpenCorner,
            cornerLoggia = LoggiaCorner,
        )
    
    # 相邻廊间的标注
    if LoggiaOpenCorner.rotation_euler.z == 0:
        if dirNext == 'NE':
            signA = 'N'
            signB = 'W'
        if dirNext == 'NW':
            signA = 'N'
            signB = 'E'
        if dirNext == 'SW':
            signA = 'S'
            signB = 'E'
        if dirNext == 'SE':
            signA = 'S'
            signB = 'W'
    else:
        if dirNext == 'NE':
            signA = 'E'
            signB = 'S'
        if dirNext == 'NW':
            signA = 'W'
            signB = 'S'
        if dirNext == 'SW':
            signA = 'W'
            signB = 'N'
        if dirNext == 'SE':
            signA = 'E'
            signB = 'N'
    LoggiaNew.ACA_data['loggia_sign'] += '/' + signA
    LoggiaOpenCorner.ACA_data['loggia_sign'] += '/' + signB

    return

# 设置回廊的螭吻显示状态
def __setLoggiaChiwen(Loggia:bpy.types.Object,dir:str):
    building,bData,oData = utils.getRoot(Loggia)

    # 如果不是庑殿、歇山、硬山、悬山，则不涉及螭吻的设置
    if bData.roof_style not in (con.ROOF_WUDIAN,
                         con.ROOF_XIESHAN,
                         con.ROOF_XUANSHAN,
                         con.ROOF_YINGSHAN):
        return

    # 根据回廊可扩展性，决定螭吻的显示
    zRot = Loggia.rotation_euler.z
    if (abs(zRot - math.radians(0)) < 0.001
        or abs(zRot - math.radians(180)) < 0.001):
        isWE = True
    else:
        isWE = False
    extSign = Loggia.ACA_data.loggia_sign
    chiwenPos = ''
    # 初始未延伸的回廊
    if extSign == '':
        if dir=='E':
            chiwenPos = 'L'
        # 初始右端
        elif dir=='W':
            chiwenPos = 'R'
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
        Loggia,con.ACA_TYPE_CHIWEN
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
            Loggia,con.ACA_TYPE_TILE_ROOT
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
def __signLoggia(loggiaBase:bpy.types.Object,
                     loggiaNew:bpy.types.Object,
                     dir):
    bData:acaData = loggiaBase.ACA_data
    mData:acaData = loggiaNew.ACA_data
    
    # 标记直线延伸的方向
    if dir in ('E','W','N','S'):
        bData.loggia_sign += '/' + dir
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
            # 横向延伸
            if dir in ('NE','SE'):
                bData.loggia_sign += '/E' 
            if dir in ('NW','SW'):
                bData.loggia_sign += '/W' 

            # 新廊间取转角后的反方向
            if dir in ('NE','NW'):
                mData.loggia_sign = '/S'
            if dir in ('SE','SW'):
                mData.loggia_sign = '/N'
        # 竖版廊间
        else:
            # 竖向延伸
            if dir in ('NE','NW'):
                bData.loggia_sign += '/N' 
            if dir in ('SE','SW'):
                bData.loggia_sign += '/S' 

            # 新廊间取转角后的反方向
            if dir in ('NE','SE'):
                mData.loggia_sign = '/W'
            if dir in ('SW','NW'):
                mData.loggia_sign = '/E'

    return

# 标识转角廊间的相邻廊间，以便在做T形或X形交叉时找回参考廊间
def __signLoggiaCorner(loggiaCorner:bpy.types.Object,
                       loggiaBase:bpy.types.Object,
                       loggiaNew:bpy.types.Object,
                       extendType):
    # 一字延伸不涉及转角廊间标注
    if extendType == EXTEND_TYPE.LINE:
        return
    
    # 转角ID
    cornerData:acaData = loggiaCorner.ACA_data

    # 老廊间关联转角(仅需在L转角记录一次)
    if extendType == EXTEND_TYPE.CORNER:
        childID = cornerData.combo_children.add()
        childID.id = loggiaBase.ACA_data.aca_id

    # 新廊间关联到转角(L转角、T转角、X转角都会记录)
    childID = cornerData.combo_children.add()
    childID.id = loggiaNew.ACA_data.aca_id

    return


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

    # 基于转角廊间，判断是分支还是十字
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