from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db.models import Q, F, Sum
from django.http import JsonResponse, HttpResponse
from django.core.paginator import Paginator

from io import BytesIO
from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.drawing.image import Image as ExcelImage
from PIL import Image as PilImage

from .models import Inventario, MovimientoInventario
from apps.usuarios.models import PerfilUsuario
from apps.depositos.models import Deposito
from apps.productos.models import Producto, ProductoContenedor
from apps.servicios.tipos_cambios import (
    obtener_tipo_cambio_usd_por_perfil,
    calcular_precios_bs,
    stock_en_cajas,
)
from decimal import Decimal

@login_required
def ver_inventario(request):
    perfil = getattr(request.user, 'perfil', None)

    if not perfil:
        messages.error(request, 'No tiene una ubicación asignada para consultar inventario')
        return redirect('dashboard')

    buscar = request.GET.get('buscar', '').strip()
    estado = request.GET.get('estado', '').strip()

    ubicaciones_inventario = [perfil]
    nombre_ubicacion = perfil.nombre_ubicacion or perfil.usuario.username

    if perfil.rol == 'tienda' and perfil.tienda_id:
        ubicaciones_inventario = list(
            PerfilUsuario.objects.filter(rol='tienda', tienda_id=perfil.tienda_id)
        )
        nombre_ubicacion = perfil.tienda.nombre if perfil.tienda else nombre_ubicacion

    # Para almacén: mostrar TODOS los productos activos con stock desde ProductoContenedor
    if perfil.rol == 'almacen':
        productos_almacen = Producto.objects.filter(
            activo=True,
            productos_contenedores__contenedor__activo=True,
        ).distinct().prefetch_related('productos_contenedores')
        
        inventarios_lista = []
        for prod in productos_almacen:
            stock_total = prod.stock  # Calcula desde ProductoContenedor
            
            # Crear objeto "fake" para compatibilidad con template
            clase_inventario = type('InventarioAlmacen', (), {
                'producto': prod,
                'cantidad': stock_total,
                'ubicacion': perfil,
                'id': f"almacen_{prod.id}",
                'fecha_actualizacion': prod.fecha_actualizacion,
                'estado_stock': 'critico' if stock_total <= prod.stock_critico 
                               else 'bajo' if stock_total <= prod.stock_bajo 
                               else 'normal'
            })()
            
            if not buscar or (
                prod.codigo.lower().find(buscar.lower()) != -1 or
                prod.nombre.lower().find(buscar.lower()) != -1 or
                (prod.categoria and prod.categoria.nombre.lower().find(buscar.lower()) != -1)
            ):
                if not estado or clase_inventario.estado_stock == estado:
                    inventarios_lista.append(clase_inventario)
    else:
        # Para tienda/depósito: usar tabla Inventario
        inventarios = Inventario.objects.select_related(
            'producto',
            'producto__categoria',
            'ubicacion'
        ).filter(ubicacion__in=ubicaciones_inventario, producto__activo=True)

        if buscar:
            inventarios = inventarios.filter(
                Q(producto__codigo__icontains=buscar)
                | Q(producto__nombre__icontains=buscar)
                | Q(producto__categoria__nombre__icontains=buscar)
            )

        inventarios_lista = list(inventarios)

        if estado in ['normal', 'bajo', 'critico']:
            inventarios_lista = [item for item in inventarios_lista if item.estado_stock == estado]

    total_items = len(inventarios_lista)
    total_unidades = sum(item.cantidad for item in inventarios_lista)

    # Paginación
    paginator = Paginator(inventarios_lista, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    # Aplicamos el cálculo solo a los productos de la página actual
    valor_dolar = obtener_tipo_cambio_usd_por_perfil(perfil)
    for item in page_obj.object_list:
        producto = item.producto
        calcular_precios_bs(producto, valor_dolar)
        stock_en_cajas(producto, cantidad=getattr(item, 'cantidad', None), target=item)

    context = {
        'inventarios': page_obj,
        'page_obj': page_obj,
        'is_paginated': page_obj.has_other_pages(),
        'paginator': paginator,
        'buscar': buscar,
        'estado': estado,
        'ubicacion_actual': perfil,
        'nombre_ubicacion': nombre_ubicacion,
        'tipo_inventario': 'tienda' if perfil.rol == 'tienda' else 'ubicacion',
        'titulo_inventario': 'Inventario de Tienda' if perfil.rol == 'tienda' else 'Inventario',
        'label_stock': 'Stock Tienda' if perfil.rol == 'tienda' else 'Stock',
        'es_tienda': perfil.rol == 'tienda',
        'es_almacen': perfil.rol == 'almacen',
        'total_items': total_items,
        'total_unidades': total_unidades,
    }
    return render(request, 'inventario/ver.html', context)


@login_required
def ver_inventario_deposito(request):
    perfil = getattr(request.user, 'perfil', None)

    if not perfil or perfil.rol != 'tienda':
        messages.error(request, 'Solo el personal de tienda puede acceder al inventario de depósito')
        return redirect('dashboard')

    if not perfil.tienda_id:
        messages.error(request, 'Su usuario no tiene una tienda asignada')
        return redirect('ver_inventario')

    buscar = request.GET.get('buscar', '').strip()
    estado = request.GET.get('estado', '').strip()

    depositos = Deposito.objects.filter(tienda_id=perfil.tienda_id).order_by('id')
    tiene_depositos_vinculados = depositos.exists()
    nombres_depositos = list(depositos.values_list('nombre', flat=True))

    ubicaciones_deposito = PerfilUsuario.objects.filter(
        rol='deposito',
        tienda_id=perfil.tienda_id,
    )

    inventarios = Inventario.objects.select_related(
        'producto',
        'producto__categoria',
        'ubicacion'
    ).filter(ubicacion__in=ubicaciones_deposito, producto__activo=True)

    if buscar:
        inventarios = inventarios.filter(
            Q(producto__codigo__icontains=buscar)
            | Q(producto__nombre__icontains=buscar)
            | Q(producto__categoria__nombre__icontains=buscar)
        )

    inventarios_lista = list(inventarios)

    if estado in ['normal', 'bajo', 'critico']:
        inventarios_lista = [item for item in inventarios_lista if item.estado_stock == estado]

    total_items = len(inventarios_lista)
    total_unidades = sum(item.cantidad for item in inventarios_lista)

    # Paginación
    paginator = Paginator(inventarios_lista, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    # Aplicar cálculo de precios y stock en cajas por ubicación (depósito) solo para la página actual
    valor_dolar = obtener_tipo_cambio_usd_por_perfil(perfil)
    for item in page_obj.object_list:
        producto = item.producto
        calcular_precios_bs(producto, valor_dolar)
        stock_en_cajas(producto, cantidad=getattr(item, 'cantidad', None), target=item)

    nombre_deposito = ', '.join(nombres_depositos) if nombres_depositos else 'Depósito no configurado'

    context = {
        'inventarios': page_obj,
        'page_obj': page_obj,
        'is_paginated': page_obj.has_other_pages(),
        'paginator': paginator,
        'buscar': buscar,
        'estado': estado,
        'ubicacion_actual': perfil,
        'nombre_ubicacion': nombre_deposito,
        'tipo_inventario': 'deposito',
        'titulo_inventario': 'Inventario Depósito',
        'label_stock': 'Stock Depósito',
        'es_tienda': True,
        'total_items': total_items,
        'total_unidades': total_unidades,
        'sin_depositos_vinculados': not tiene_depositos_vinculados,
    }
    return render(request, 'inventario/ver.html', context)

@login_required
def ver_inventario_ubicacion(request, ubicacion_id):
    perfil = getattr(request.user, 'perfil', None)
    if not perfil or perfil.rol not in ['administrador', 'almacen']:
        messages.error(request, 'No tiene permisos para consultar inventario de otra ubicación')
        return redirect('ver_inventario')

    ubicacion = get_object_or_404(PerfilUsuario, id=ubicacion_id)
    inventarios_qs = Inventario.objects.select_related('producto', 'ubicacion').filter(ubicacion=ubicacion)

    inventarios_lista = list(inventarios_qs)
    total_items = len(inventarios_lista)
    total_unidades = sum(item.cantidad for item in inventarios_lista)

    paginator = Paginator(inventarios_lista, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    context = {
        'inventarios': page_obj,
        'page_obj': page_obj,
        'is_paginated': page_obj.has_other_pages(),
        'paginator': paginator,
        'ubicacion_actual': ubicacion,
        'es_tienda': ubicacion.rol == 'tienda',
        'total_items': total_items,
        'total_unidades': total_unidades,
        'buscar': '',
        'estado': '',
    }
    return render(request, 'inventario/ver.html', context)

@login_required
def asignar_precio(request, producto_id):
    messages.info(request, 'Funcionalidad disponible desde Gestión de Productos')
    return redirect('listar_productos')

@login_required
def listar_movimientos(request):
    perfil = getattr(request.user, 'perfil', None)
    if not perfil:
        messages.error(request, 'No tiene una ubicación asignada para consultar movimientos')
        return redirect('dashboard')

    movimientos = MovimientoInventario.objects.select_related('producto', 'ubicacion').filter(
        ubicacion=perfil
    )[:200]

    return render(request, 'inventario/movimientos.html', {'movimientos': movimientos})

# INVENTARIO GENERAL CONSOLIDADO PARA ADMIN, ALMACÉN, TIENDA ONLINE Y TIENDA
@login_required
def ver_inventario_general(request):
    """Vista de inventario general consolidado para Admin, Almacén, Tienda Online y Tienda"""
    perfil = getattr(request.user, 'perfil', None)
    
    # Verificar permisos: solo admin, almacen, tienda_online y tienda
    if not perfil or perfil.rol not in ['administrador', 'almacen', 'tienda_online', 'tienda']:
        messages.error(request, 'No tiene permisos para acceder al inventario general')
        return redirect('dashboard')
    
    # Obtener parámetros de filtros
    buscar = request.GET.get('buscar', '').strip()
    estado = request.GET.get('estado', '').strip()
    categoria_id = request.GET.get('categoria', '').strip()
    tipo_ubicacion = request.GET.get('tipo_ubicacion', '').strip()
    stock_minimo = request.GET.get('stock_minimo', '').strip()
    ordenar_por = request.GET.get('ordenar', 'nombre').strip()
    
    # Nuevos filtros: rol y ubicación específica
    rol_filtro = request.GET.get('rol_filtro', '').strip()
    ubicacion_filtro_id = request.GET.get('ubicacion_filtro', '').strip()
    
    # Detectar tipo de vista (normal o avanzada)
    vista_tipo = request.GET.get('vista_tipo', 'normal').strip()
    valor_dolar = obtener_tipo_cambio_usd_por_perfil(perfil)
    
    # Obtener todos los productos activos
    productos = Producto.objects.filter(activo=True).prefetch_related(
        'productos_contenedores',
        'inventario_set__ubicacion__almacen',
        'inventario_set__ubicacion__tienda'
    ).select_related('categoria')

    if perfil.rol == 'almacen':
        productos = productos.filter(
            productos_contenedores__contenedor__activo=True
        ).distinct()
    
    # Aplicar filtro de búsqueda
    if buscar:
        productos = productos.filter(
            Q(codigo__icontains=buscar) |
            Q(nombre__icontains=buscar) |
            Q(categoria__nombre__icontains=buscar)
        )
    
    # Aplicar filtro de categoría
    if categoria_id:
        productos = productos.filter(categoria_id=categoria_id)
    
    # Consolidar inventario por producto con detalles de ubicaciones
    inventario_consolidado = []
    
    for producto in productos:
        # Stock en almacén (desde ProductoContenedor)
        stock_almacen = producto.stock
        
        # Obtener detalles de stock por ubicación específica
        ubicaciones_detalle = []
        
        # Almacenes - obtener el nombre del almacén y agregar al detalle
        perfiles_almacen = PerfilUsuario.objects.filter(rol='almacen', activo=True).select_related('almacen')
        almacenes_info = []
        seen = set()
        for perfil_alm in perfiles_almacen:
            # Evitar duplicados normalizando (ignorar mayúsculas y espacios)
            nombre_almacen = perfil_alm.almacen.nombre if perfil_alm.almacen else perfil_alm.nombre_ubicacion or 'Almacén'
            key = (nombre_almacen or '').strip().lower()
            if key and key not in seen:
                seen.add(key)
                almacenes_info.append(nombre_almacen.strip())
        nombre_almacenes = ', '.join(almacenes_info) if almacenes_info else 'Almacén'
        
        # Agregar el stock del almacén al detalle
        if stock_almacen > 0:
            ubicaciones_detalle.append({
                'nombre': f"Almacén - {nombre_almacenes}",
                'cantidad': stock_almacen,
                'rol': 'almacen'
            })
        
        # Inventarios por ubicación detallada (excluir almacenes ya que vienen de ProductoContenedor)
        inventarios_ubicacion = Inventario.objects.filter(
            producto=producto
        ).exclude(ubicacion__rol='almacen').select_related('ubicacion', 'ubicacion__tienda', 'ubicacion__almacen')
        
        for inv in inventarios_ubicacion:
            ubicacion_nombre = ''
            if inv.ubicacion.rol == 'deposito':
                if inv.ubicacion.tienda:
                    ubicacion_nombre = f"Depósito - {inv.ubicacion.tienda.nombre}"
                else:
                    ubicacion_nombre = f"Depósito - {inv.ubicacion.nombre_ubicacion or 'Sin nombre'}"
            elif inv.ubicacion.rol == 'tienda':
                if inv.ubicacion.tienda:
                    ubicacion_nombre = f"Tienda - {inv.ubicacion.tienda.nombre}"
                else:
                    ubicacion_nombre = f"Tienda - {inv.ubicacion.nombre_ubicacion or 'Sin nombre'}"
            elif inv.ubicacion.rol == 'tienda_online':
                ubicacion_nombre = f"T. Online - {inv.ubicacion.nombre_ubicacion or 'Tienda Virtual'}"
            else:
                # Para cualquier otro rol no contemplado
                ubicacion_nombre = inv.ubicacion.nombre_ubicacion or f"{inv.ubicacion.get_rol_display()}"
            
            ubicaciones_detalle.append({
                'nombre': ubicacion_nombre,
                'cantidad': inv.cantidad,
                'rol': inv.ubicacion.rol
            })
        
        # Totales por tipo
        stock_depositos = sum(u['cantidad'] for u in ubicaciones_detalle if u['rol'] == 'deposito')
        stock_tiendas = sum(u['cantidad'] for u in ubicaciones_detalle if u['rol'] == 'tienda')
        stock_tiendas_virtuales = sum(u['cantidad'] for u in ubicaciones_detalle if u['rol'] == 'tienda_online')
        
        # Total consolidado
        total_stock = stock_almacen + stock_depositos + stock_tiendas + stock_tiendas_virtuales
        
        # Determinar estado según el total
        if total_stock <= producto.stock_critico:
            estado_stock = 'critico'
        elif total_stock <= producto.stock_bajo:
            estado_stock = 'bajo'
        else:
            estado_stock = 'normal'
        
        # Crear objeto consolidado
        item = {
            'producto': producto,
            'stock_almacen': stock_almacen,
            'nombre_almacenes': nombre_almacenes,
            'ubicaciones_detalle': ubicaciones_detalle,
            'stock_depositos': stock_depositos,
            'stock_tiendas': stock_tiendas,
            'stock_tiendas_virtuales': stock_tiendas_virtuales,
            'total_stock': total_stock,
            'estado_stock': estado_stock,
            'fecha_actualizacion': producto.fecha_actualizacion,
        }
        
        # Aplicar filtros
        agregar_item = True
        
        # Filtrar por estado
        if estado and estado_stock != estado:
            agregar_item = False
        
        # Filtrar por tipo de ubicación
        if tipo_ubicacion and agregar_item:
            if tipo_ubicacion == 'almacen' and stock_almacen == 0:
                agregar_item = False
            elif tipo_ubicacion == 'deposito' and stock_depositos == 0:
                agregar_item = False
            elif tipo_ubicacion == 'tienda' and stock_tiendas == 0:
                agregar_item = False
            elif tipo_ubicacion == 'tienda_online' and stock_tiendas_virtuales == 0:
                agregar_item = False
        
        # Filtrar por stock mínimo
        if stock_minimo and agregar_item:
            try:
                min_stock = int(stock_minimo)
                if total_stock < min_stock:
                    agregar_item = False
            except ValueError:
                pass
        
        # Filtrar por rol específico
        if rol_filtro and agregar_item:
            tiene_stock_en_rol = False
            for ub in ubicaciones_detalle:
                if ub['rol'] == rol_filtro and ub['cantidad'] > 0:
                    tiene_stock_en_rol = True
                    break
            if not tiene_stock_en_rol:
                agregar_item = False
        
        # Filtrar por ubicación específica
        if ubicacion_filtro_id and agregar_item:
            tiene_stock_en_ubicacion = False
            try:
                ubicacion_id_int = int(ubicacion_filtro_id)
                # Verificar si hay stock en esa ubicación específica
                if rol_filtro == 'almacen':
                    # Para almacén, verificar si es el perfil de almacén correcto
                    perfil_almacen = PerfilUsuario.objects.filter(id=ubicacion_id_int, rol='almacen').first()
                    if perfil_almacen and stock_almacen > 0:
                        tiene_stock_en_ubicacion = True
                else:
                    # Para otras ubicaciones, buscar en inventario
                    inv_ubicacion = Inventario.objects.filter(
                        producto=producto,
                        ubicacion_id=ubicacion_id_int,
                        cantidad__gt=0
                    ).first()
                    if inv_ubicacion:
                        tiene_stock_en_ubicacion = True
                
                if not tiene_stock_en_ubicacion:
                    agregar_item = False
            except ValueError:
                pass
        
        if agregar_item:
            inventario_consolidado.append(item)
    
    # Aplicar ordenamiento
    if ordenar_por == 'codigo':
        inventario_consolidado.sort(key=lambda x: x['producto'].codigo)
    elif ordenar_por == 'nombre':
        inventario_consolidado.sort(key=lambda x: x['producto'].nombre.lower())
    elif ordenar_por == 'stock_asc':
        inventario_consolidado.sort(key=lambda x: x['total_stock'])
    elif ordenar_por == 'stock_desc':
        inventario_consolidado.sort(key=lambda x: x['total_stock'], reverse=True)
    elif ordenar_por == 'estado':
        orden_estado = {'critico': 0, 'bajo': 1, 'normal': 2}
        inventario_consolidado.sort(key=lambda x: orden_estado.get(x['estado_stock'], 3))
    else:  # Por defecto: nombre
        inventario_consolidado.sort(key=lambda x: x['producto'].nombre.lower())
    
    # Calcular totales
    total_items = len(inventario_consolidado)
    total_unidades = sum(item['total_stock'] for item in inventario_consolidado)
    total_almacen = sum(item['stock_almacen'] for item in inventario_consolidado)
    total_depositos = sum(item['stock_depositos'] for item in inventario_consolidado)
    total_tiendas = sum(item['stock_tiendas'] for item in inventario_consolidado)
    total_tiendas_virtuales = sum(item['stock_tiendas_virtuales'] for item in inventario_consolidado)
    
    # Obtener categorías para el filtro
    from apps.productos.models import Categoria
    categorias = Categoria.objects.filter(activo=True).order_by('nombre')
    
    # Verificar si es vista simplificada (ubicación específica seleccionada)
    vista_simplificada = False
    nombre_ubicacion_filtrada = ""
    tipo_rol_filtrado = ""
    
    # Determinar si es vista normal (Filtros Normales) o avanzada
    vista_normal = (vista_tipo == 'normal')
    
    # Crear inventario expandido (una fila por ubicación)
    inventario_expandido = []

    for item in inventario_consolidado:
        producto = item['producto']
        calcular_precios_bs(producto, valor_dolar)

        # Expandir por cada ubicación que tenga stock
        for ubicacion in item['ubicaciones_detalle']:
            if ubicacion['cantidad'] > 0:
                # Determinar tipo de rol y nombre
                tipo_rol = ""
                if ubicacion['rol'] == 'almacen':
                    tipo_rol = 'Almacén'
                elif ubicacion['rol'] == 'deposito':
                    tipo_rol = 'Depósito'
                elif ubicacion['rol'] == 'tienda':
                    tipo_rol = 'Tienda'
                elif ubicacion['rol'] == 'tienda_online':
                    tipo_rol = 'Tienda Online'

                # Extraer solo el nombre de la ubicación (sin el prefijo "Almacén -", etc.)
                nombre_ubicacion = ubicacion['nombre']
                if ' - ' in nombre_ubicacion:
                    nombre_ubicacion = nombre_ubicacion.split(' - ', 1)[1]

                # Determinar estado según el stock
                if ubicacion['cantidad'] <= producto.stock_critico:
                    estado_item = 'critico'
                elif ubicacion['cantidad'] <= producto.stock_bajo:
                    estado_item = 'bajo'
                else:
                    estado_item = 'normal'

                # Calcular cajas y precios a partir del producto (precios en BD)
                unidades_por_caja = producto.unidades_por_caja or 1
                try:
                    unidades_int = int(unidades_por_caja) if unidades_por_caja else 1
                except Exception:
                    unidades_int = 1

                cantidad = ubicacion['cantidad'] or 0
                # Cajas enteras completas
                cajas = int(cantidad // unidades_int) if unidades_int else 0

                # Precio por caja: usar precio_caja si está definido, si no calcular desde precio_unidad
                precio_caja = None
                if getattr(producto, 'precio_caja_bs', None) and producto.precio_caja_bs and producto.precio_caja_bs > 0:
                    precio_caja = producto.precio_caja_bs
                else:
                    precio_caja = 0
                # Precio por mayor: usar precio_mayor si existe, si no fallback a precio_caja
                if getattr(producto, 'precio_mayor_bs', None) and producto.precio_mayor_bs and producto.precio_mayor_bs > 0:
                    precio_mayor = producto.precio_mayor_bs
                else:
                    precio_mayor = 0 

                inventario_expandido.append({
                    'producto': producto,
                    'tipo_rol': tipo_rol,
                    'nombre_ubicacion': nombre_ubicacion,
                    'stock': ubicacion['cantidad'],
                    'cajas': cajas,
                    'precio_caja': precio_caja,
                    'precio_mayor': precio_mayor,
                    'estado': estado_item,
                    'fecha_actualizacion': item['fecha_actualizacion'],
                })

    if vista_normal:
        # Aplicar filtros de rol si están activos
        if rol_filtro:
            rol_map = {
                'almacen': 'Almacén',
                'deposito': 'Depósito',
                'tienda': 'Tienda',
                'tienda_online': 'Tienda Online'
            }
            tipo_rol_buscado = rol_map.get(rol_filtro, '')
            inventario_expandido = [item for item in inventario_expandido if item['tipo_rol'] == tipo_rol_buscado]
        
        # Aplicar filtro de ubicación específica
        if ubicacion_filtro_id:
            try:
                ubicacion_id = int(ubicacion_filtro_id)
                perfil_ubicacion = PerfilUsuario.objects.filter(id=ubicacion_id).first()
                if perfil_ubicacion:
                    nombre_buscado = ""
                    if perfil_ubicacion.almacen:
                        nombre_buscado = perfil_ubicacion.almacen.nombre
                    elif perfil_ubicacion.tienda:
                        nombre_buscado = perfil_ubicacion.tienda.nombre
                    else:
                        nombre_buscado = perfil_ubicacion.nombre_ubicacion or ""
                    
                    inventario_expandido = [item for item in inventario_expandido if item['nombre_ubicacion'] == nombre_buscado]
            except (ValueError, AttributeError):
                pass
    
    if ubicacion_filtro_id and rol_filtro:
        try:
            ubicacion_id = int(ubicacion_filtro_id)
            perfil_ubicacion = PerfilUsuario.objects.filter(id=ubicacion_id).first()
            
            if perfil_ubicacion:
                vista_simplificada = True
                
                if rol_filtro == 'almacen':
                    nombre_ubicacion_filtrada = perfil_ubicacion.almacen.nombre if perfil_ubicacion.almacen else (perfil_ubicacion.nombre_ubicacion or 'Almacén')
                    tipo_rol_filtrado = 'Almacén'
                elif rol_filtro == 'deposito':
                    nombre_ubicacion_filtrada = perfil_ubicacion.tienda.nombre if perfil_ubicacion.tienda else (perfil_ubicacion.nombre_ubicacion or 'Depósito')
                    tipo_rol_filtrado = 'Depósito'
                elif rol_filtro == 'tienda':
                    nombre_ubicacion_filtrada = perfil_ubicacion.tienda.nombre if perfil_ubicacion.tienda else (perfil_ubicacion.nombre_ubicacion or 'Tienda')
                    tipo_rol_filtrado = 'Tienda'
                elif rol_filtro == 'tienda_online':
                    nombre_ubicacion_filtrada = perfil_ubicacion.nombre_ubicacion or 'Tienda Virtual'
                    tipo_rol_filtrado = 'Tienda Online'
        except (ValueError, AttributeError):
            pass
    
    # Contar filtros activos
    filtros_activos = sum([
        1 if buscar else 0,
        1 if estado else 0,
        1 if categoria_id else 0,
        1 if tipo_ubicacion else 0,
        1 if stock_minimo else 0,
        1 if rol_filtro else 0,
        1 if ubicacion_filtro_id else 0
    ])
    
    # Paginación (para ambas vistas)
    page_number = request.GET.get('page')

    paginator_normal = Paginator(inventario_expandido, 10)
    page_obj_normal = paginator_normal.get_page(page_number)

    paginator_avanzada = Paginator(inventario_consolidado, 10)
    page_obj_avanzada = paginator_avanzada.get_page(page_number)

    params = request.GET.copy()
    if 'page' in params:
        params.pop('page')
    querystring = params.urlencode()

    context = {
        'inventario_consolidado': page_obj_avanzada,
        'inventario_expandido': page_obj_normal,
        'vista_normal': vista_normal,
        'vista_tipo': vista_tipo,
        'buscar': buscar,
        'estado': estado,
        'categoria_id': categoria_id,
        'tipo_ubicacion': tipo_ubicacion,
        'stock_minimo': stock_minimo,
        'ordenar_por': ordenar_por,
        'categorias': categorias,
        'filtros_activos': filtros_activos,
        'ubicacion_actual': perfil,
        'es_inventario_general': True,
        'total_items': total_items,
        'total_unidades': total_unidades,
        'total_almacen': total_almacen,
        'total_depositos': total_depositos,
        'total_tiendas': total_tiendas,
        'total_tiendas_virtuales': total_tiendas_virtuales,
        'rol_filtro': rol_filtro,
        'ubicacion_filtro_id': ubicacion_filtro_id,
        'vista_simplificada': vista_simplificada,
        'nombre_ubicacion_filtrada': nombre_ubicacion_filtrada,
        'tipo_rol_filtrado': tipo_rol_filtrado,
        'valor_dolar': valor_dolar,

        'page_obj_normal': page_obj_normal,
        'is_paginated_normal': page_obj_normal.has_other_pages(),
        'paginator_normal': paginator_normal,
        'page_obj_avanzada': page_obj_avanzada,
        'is_paginated_avanzada': page_obj_avanzada.has_other_pages(),
        'paginator_avanzada': paginator_avanzada,
        'querystring': querystring,
    }
    
    return render(request, 'inventario/general.html', context)


def _imagen_excel_optimizada(foto, tamaño=96):
    """Descarga/abre la foto y la convierte en una miniatura liviana para Excel."""
    if not foto:
        return None
    try:
        clave = getattr(foto, 'name', str(foto))
        cache = getattr(_imagen_excel_optimizada, '_cache', None)
        if cache is None:
            cache = {}
            _imagen_excel_optimizada._cache = cache
        if clave in cache:
            return BytesIO(cache[clave])

        if hasattr(foto, 'open'):
            foto.open('rb')
            contenido = foto.read()
        else:
            contenido = foto
        if not contenido:
            return None

        entrada = BytesIO(contenido)
        imagen = PilImage.open(entrada)
        imagen = imagen.convert('RGB')

        imagen.thumbnail((tamaño, tamaño), PilImage.Resampling.LANCZOS)
        salida = BytesIO()
        imagen.save(salida, format='JPEG', quality=72, optimize=True)
        datos = salida.getvalue()
        cache[clave] = datos
        return BytesIO(datos)
    except Exception:
        return None


def _estilo_tabla_inventario(ws, encabezados, ultima_fila):
    """Aplica diseño compacto y legible al inventario exportado."""
    ws.freeze_panes = 'A5'
    ws.sheet_view.showGridLines = False
    ws.auto_filter.ref = f"A4:{chr(64 + len(encabezados))}{ultima_fila}"

    borde = Border(
        left=Side(style='thin', color='D9E2F3'),
        right=Side(style='thin', color='D9E2F3'),
        top=Side(style='thin', color='D9E2F3'),
        bottom=Side(style='thin', color='D9E2F3'),
    )

    for celda in ws[4]:
        celda.fill = PatternFill('solid', fgColor='1F4E78')
        celda.font = Font(color='FFFFFF', bold=True)
        celda.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        celda.border = borde
    ws.row_dimensions[4].height = 28

    for fila in range(5, ultima_fila + 1):
        ws.row_dimensions[fila].height = 62
        for celda in ws[fila]:
            celda.border = borde
            celda.alignment = Alignment(vertical='center', wrap_text=True)

    anchos = {
        1: 12, 2: 14, 3: 30, 4: 22, 5: 26,
        6: 16, 7: 18, 8: 14, 9: 14, 10: 16,
        11: 16, 12: 13,
    }
    for columna, ancho in anchos.items():
        ws.column_dimensions[chr(64 + columna)].width = ancho


@login_required
def exportar_inventario_general(request):
    """Exporta todos los resultados coincidentes con los filtros actuales, no solo la página."""
    perfil = getattr(request.user, 'perfil', None)
    if not perfil or perfil.rol not in ['administrador', 'almacen', 'tienda_online', 'tienda']:
        return HttpResponse('No tiene permisos', status=403)

    buscar = request.GET.get('buscar', '').strip()
    estado = request.GET.get('estado', '').strip()
    categoria_id = request.GET.get('categoria', '').strip()
    tipo_ubicacion = request.GET.get('tipo_ubicacion', '').strip()
    stock_minimo = request.GET.get('stock_minimo', '').strip()
    ordenar_por = request.GET.get('ordenar', 'nombre').strip()
    rol_filtro = request.GET.get('rol_filtro', '').strip()
    ubicacion_filtro_id = request.GET.get('ubicacion_filtro', '').strip()
    vista_exportacion = request.GET.get('vista_exportacion', 'normal').strip()

    productos = Producto.objects.filter(activo=True).prefetch_related(
        'productos_contenedores',
        'inventario_set__ubicacion__almacen',
        'inventario_set__ubicacion__tienda',
    ).select_related('categoria')

    if perfil.rol == 'almacen':
        productos = productos.filter(productos_contenedores__contenedor__activo=True).distinct()

    if buscar:
        productos = productos.filter(
            Q(codigo__icontains=buscar)
            | Q(nombre__icontains=buscar)
            | Q(categoria__nombre__icontains=buscar)
        )
    if categoria_id:
        productos = productos.filter(categoria_id=categoria_id)

    inventario_consolidado = []
    for producto in productos:
        stock_almacen = producto.stock
        ubicaciones_detalle = []

        perfiles_almacen = PerfilUsuario.objects.filter(rol='almacen', activo=True).select_related('almacen')
        almacenes_info = []
        seen = set()
        for perfil_alm in perfiles_almacen:
            nombre_almacen = perfil_alm.almacen.nombre if perfil_alm.almacen else (perfil_alm.nombre_ubicacion or 'Almacén')
            key = (nombre_almacen or '').strip().lower()
            if key and key not in seen:
                seen.add(key)
                almacenes_info.append(nombre_almacen.strip())
        nombre_almacenes = ', '.join(almacenes_info) if almacenes_info else 'Almacén'

        if stock_almacen > 0:
            ubicaciones_detalle.append({'nombre': f'Almacén - {nombre_almacenes}', 'cantidad': stock_almacen, 'rol': 'almacen'})

        inventarios_ubicacion = Inventario.objects.filter(producto=producto).exclude(
            ubicacion__rol='almacen'
        ).select_related('ubicacion', 'ubicacion__tienda', 'ubicacion__almacen')

        for inv in inventarios_ubicacion:
            if inv.ubicacion.rol == 'deposito':
                nombre = inv.ubicacion.tienda.nombre if inv.ubicacion.tienda else (inv.ubicacion.nombre_ubicacion or 'Depósito')
                ubicacion_nombre = f'Depósito - {nombre}'
            elif inv.ubicacion.rol == 'tienda':
                nombre = inv.ubicacion.tienda.nombre if inv.ubicacion.tienda else (inv.ubicacion.nombre_ubicacion or 'Tienda')
                ubicacion_nombre = f'Tienda - {nombre}'
            elif inv.ubicacion.rol == 'tienda_online':
                ubicacion_nombre = f"T. Online - {inv.ubicacion.nombre_ubicacion or 'Tienda Virtual'}"
            else:
                ubicacion_nombre = inv.ubicacion.nombre_ubicacion or inv.ubicacion.get_rol_display()
            ubicaciones_detalle.append({'nombre': ubicacion_nombre, 'cantidad': inv.cantidad, 'rol': inv.ubicacion.rol})

        stock_depositos = sum(u['cantidad'] for u in ubicaciones_detalle if u['rol'] == 'deposito')
        stock_tiendas = sum(u['cantidad'] for u in ubicaciones_detalle if u['rol'] == 'tienda')
        stock_tiendas_virtuales = sum(u['cantidad'] for u in ubicaciones_detalle if u['rol'] == 'tienda_online')
        total_stock = stock_almacen + stock_depositos + stock_tiendas + stock_tiendas_virtuales

        if total_stock <= producto.stock_critico:
            estado_stock = 'critico'
        elif total_stock <= producto.stock_bajo:
            estado_stock = 'bajo'
        else:
            estado_stock = 'normal'

        agregar = True
        if estado and estado_stock != estado:
            agregar = False
        if tipo_ubicacion:
            cantidades_tipo = {
                'almacen': stock_almacen,
                'deposito': stock_depositos,
                'tienda': stock_tiendas,
                'tienda_online': stock_tiendas_virtuales,
            }
            if cantidades_tipo.get(tipo_ubicacion, 0) == 0:
                agregar = False
        if stock_minimo:
            try:
                if total_stock < int(stock_minimo):
                    agregar = False
            except ValueError:
                pass
        if rol_filtro:
            if not any(u['rol'] == rol_filtro and u['cantidad'] > 0 for u in ubicaciones_detalle):
                agregar = False
        if ubicacion_filtro_id:
            try:
                ubicacion_id = int(ubicacion_filtro_id)
                if rol_filtro == 'almacen':
                    perfil_almacen = PerfilUsuario.objects.filter(id=ubicacion_id, rol='almacen').first()
                    if not (perfil_almacen and stock_almacen > 0):
                        agregar = False
                elif not Inventario.objects.filter(producto=producto, ubicacion_id=ubicacion_id, cantidad__gt=0).exists():
                    agregar = False
            except ValueError:
                pass

        if agregar:
            inventario_consolidado.append({
                'producto': producto,
                'stock_almacen': stock_almacen,
                'nombre_almacenes': nombre_almacenes,
                'ubicaciones_detalle': ubicaciones_detalle,
                'stock_depositos': stock_depositos,
                'stock_tiendas': stock_tiendas,
                'stock_tiendas_virtuales': stock_tiendas_virtuales,
                'total_stock': total_stock,
                'estado_stock': estado_stock,
            })

    if ordenar_por == 'codigo':
        inventario_consolidado.sort(key=lambda x: x['producto'].codigo)
    elif ordenar_por == 'stock_asc':
        inventario_consolidado.sort(key=lambda x: x['total_stock'])
    elif ordenar_por == 'stock_desc':
        inventario_consolidado.sort(key=lambda x: x['total_stock'], reverse=True)
    elif ordenar_por == 'estado':
        orden = {'critico': 0, 'bajo': 1, 'normal': 2}
        inventario_consolidado.sort(key=lambda x: orden.get(x['estado_stock'], 3))
    else:
        inventario_consolidado.sort(key=lambda x: x['producto'].nombre.lower())

    wb = Workbook()
    ws = wb.active
    ws.title = 'Inventario General'
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.page_setup.orientation = 'landscape'

    valor_dolar = obtener_tipo_cambio_usd_por_perfil(perfil)

    if vista_exportacion == 'avanzada':
        encabezados = ['FOTO', 'CÓDIGO', 'PRODUCTO', 'CATEGORÍA', 'DESCRIPCIÓN', 'ALMACÉN / NOMBRE', 'STOCK ALMACÉN', 'DEPÓSITOS', 'TIENDAS', 'T. ONLINE', 'TOTAL', 'ESTADO']
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(encabezados))
        ws['A1'] = 'INVENTARIO GENERAL CONSOLIDADO'
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(encabezados))
        ws['A2'] = f'Exportado el {date.today().strftime("%d/%m/%Y")} - {len(inventario_consolidado)} productos'
    else:
        encabezados = ['FOTO', 'CÓDIGO', 'PRODUCTO', 'CATEGORÍA', 'DESCRIPCIÓN', 'ROL', 'UBICACIÓN', 'STOCK', 'CAJAS', 'PRECIO CAJA', 'PRECIO MAYOR', 'ESTADO']
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(encabezados))
        ws['A1'] = 'INVENTARIO GENERAL - VISTA NORMAL'

    ws['A1'].font = Font(size=16, bold=True, color='FFFFFF')
    ws['A1'].fill = PatternFill('solid', fgColor='203864')
    ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[1].height = 32
    ws['A2'].font = Font(size=10, italic=True, color='44546A')
    ws['A2'].alignment = Alignment(horizontal='center')

    for columna, titulo in enumerate(encabezados, start=1):
        ws.cell(row=4, column=columna, value=titulo)

    fila_excel = 5
    if vista_exportacion == 'avanzada':
        for item in inventario_consolidado:
            producto = item['producto']
            valores = [
                '', producto.codigo, producto.nombre,
                producto.categoria.nombre if producto.categoria else '',
                producto.descripcion or 'Sin descripción',
                item['nombre_almacenes'], item['stock_almacen'],
                item['stock_depositos'], item['stock_tiendas'],
                item['stock_tiendas_virtuales'], item['total_stock'],
                item['estado_stock'].upper(),
            ]
            for col, valor in enumerate(valores, start=1):
                ws.cell(row=fila_excel, column=col, value=valor)
            miniatura = _imagen_excel_optimizada(producto.foto)
            if miniatura:
                imagen_excel = ExcelImage(miniatura)
                imagen_excel.width = 72
                imagen_excel.height = 72
                ws.add_image(imagen_excel, f'A{fila_excel}')
            fila_excel += 1
    else:
        filas_exportadas = []
        for item in inventario_consolidado:
            producto = item['producto']
            calcular_precios_bs(producto, valor_dolar)
            for ubicacion in item['ubicaciones_detalle']:
                if ubicacion['cantidad'] <= 0:
                    continue
                if rol_filtro:
                    if ubicacion['rol'] != rol_filtro:
                        continue
                if ubicacion_filtro_id:
                    try:
                        perfil_ubicacion = PerfilUsuario.objects.filter(id=int(ubicacion_filtro_id)).first()
                        nombre_buscado = ''
                        if perfil_ubicacion:
                            if perfil_ubicacion.almacen:
                                nombre_buscado = perfil_ubicacion.almacen.nombre
                            elif perfil_ubicacion.tienda:
                                nombre_buscado = perfil_ubicacion.tienda.nombre
                            else:
                                nombre_buscado = perfil_ubicacion.nombre_ubicacion or ''
                        nombre_visible = ubicacion['nombre'].split(' - ', 1)[1] if ' - ' in ubicacion['nombre'] else ubicacion['nombre']
                        if nombre_visible != nombre_buscado:
                            continue
                    except (ValueError, AttributeError):
                        pass

                rol_nombre = {'almacen': 'Almacén', 'deposito': 'Depósito', 'tienda': 'Tienda', 'tienda_online': 'Tienda Online'}.get(ubicacion['rol'], ubicacion['rol'])
                nombre_ubicacion = ubicacion['nombre'].split(' - ', 1)[1] if ' - ' in ubicacion['nombre'] else ubicacion['nombre']
                unidades_por_caja = producto.unidades_por_caja or 1
                cajas = int((ubicacion['cantidad'] or 0) // unidades_por_caja)
                if ubicacion['cantidad'] <= producto.stock_critico:
                    estado_item = 'critico'
                elif ubicacion['cantidad'] <= producto.stock_bajo:
                    estado_item = 'bajo'
                else:
                    estado_item = 'normal'

                filas_exportadas.append({
                    'producto': producto,
                    'rol': rol_nombre,
                    'ubicacion': nombre_ubicacion,
                    'stock': ubicacion['cantidad'],
                    'cajas': cajas,
                    'precio_caja': getattr(producto, 'precio_caja_bs', 0) or 0,
                    'precio_mayor': getattr(producto, 'precio_mayor_bs', 0) or 0,
                    'estado': estado_item,
                })

        filas_exportadas.sort(key=lambda x: (x['producto'].nombre.lower(), x['rol'].lower(), x['ubicacion'].lower()))
        for fila in filas_exportadas:
            producto = fila['producto']
            valores = [
                '', producto.codigo, producto.nombre,
                producto.categoria.nombre if producto.categoria else '',
                producto.descripcion or 'Sin descripción', fila['rol'], fila['ubicacion'],
                fila['stock'], fila['cajas'], fila['precio_caja'], fila['precio_mayor'], fila['estado'].upper(),
            ]
            for col, valor in enumerate(valores, start=1):
                celda = ws.cell(row=fila_excel, column=col, value=valor)
                if col in (10, 11):
                    celda.number_format = 'Bs. #,##0.00'
            miniatura = _imagen_excel_optimizada(producto.foto)
            if miniatura:
                imagen_excel = ExcelImage(miniatura)
                imagen_excel.width = 72
                imagen_excel.height = 72
                ws.add_image(imagen_excel, f'A{fila_excel}')
            fila_excel += 1

    ultima_fila = max(fila_excel - 1, 4)
    _estilo_tabla_inventario(ws, encabezados, ultima_fila)

    for fila in range(5, ultima_fila + 1):
        estado_celda = ws.cell(row=fila, column=len(encabezados)).value
        if estado_celda == 'CRITICO':
            for celda in ws[fila]:
                celda.fill = PatternFill('solid', fgColor='FDE9E7')
        elif estado_celda == 'BAJO':
            for celda in ws[fila]:
                celda.fill = PatternFill('solid', fgColor='FFF2CC')

    salida = BytesIO()
    wb.save(salida)
    salida.seek(0)

    nombre = f'inventario_{vista_exportacion}_{date.today().strftime("%Y-%m-%d")}.xlsx'
    response = HttpResponse(
        salida.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="{nombre}"'
    return response


@login_required
def obtener_ubicaciones_por_rol(request):
    """
    Vista AJAX para obtener ubicaciones según el rol seleccionado
    """
    rol = request.GET.get('rol', '')
    
    ubicaciones = []
    
    if rol == 'almacen':
        # Obtener almacenes
        perfiles = PerfilUsuario.objects.filter(
            rol='almacen',
            activo=True
        ).select_related('almacen')
        
        for perfil in perfiles:
            nombre = perfil.almacen.nombre if perfil.almacen else (perfil.nombre_ubicacion or 'Almacén')
            ubicaciones.append({
                'id': perfil.id,
                'nombre': nombre
            })
    
    elif rol == 'deposito':
        # Obtener depósitos
        perfiles = PerfilUsuario.objects.filter(
            rol='deposito',
            activo=True
        ).select_related('tienda')
        
        for perfil in perfiles:
            nombre = perfil.tienda.nombre if perfil.tienda else (perfil.nombre_ubicacion or 'Depósito')
            ubicaciones.append({
                'id': perfil.id,
                'nombre': nombre
            })
    
    elif rol == 'tienda':
        # Obtener tiendas
        perfiles = PerfilUsuario.objects.filter(
            rol='tienda',
            activo=True
        ).select_related('tienda')
        
        for perfil in perfiles:
            nombre = perfil.tienda.nombre if perfil.tienda else (perfil.nombre_ubicacion or 'Tienda')
            ubicaciones.append({
                'id': perfil.id,
                'nombre': nombre
            })
    
    elif rol == 'tienda_online':
        # Obtener tiendas online
        perfiles = PerfilUsuario.objects.filter(
            rol='tienda_online',
            activo=True
        )
        
        for perfil in perfiles:
            nombre = perfil.nombre_ubicacion or 'Tienda Virtual'
            ubicaciones.append({
                'id': perfil.id,
                'nombre': nombre
            })
    
    return JsonResponse({'ubicaciones': ubicaciones})
