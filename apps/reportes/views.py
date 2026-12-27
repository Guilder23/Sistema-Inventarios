from django.shortcuts import render, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse, HttpResponseForbidden
from django.db.models import Q, Sum, Count
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
from apps.productos.models import Producto, ProductoContenedor, Contenedor, Categoria
from apps.ventas.models import Venta, DetalleVenta, SesionCaja, AmortizacionCredito
from apps.usuarios.models import PerfilUsuario
from django.contrib.auth.models import User
from datetime import datetime, timedelta, date, time
from io import BytesIO
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.drawing.image import Image as ExcelImage
from PIL import Image as PilImage
import csv


def _es_administrador_auditor(user):
    perfil = getattr(user, 'perfil', None)
    return bool(user.is_superuser or (perfil and perfil.rol == 'administrador'))

@login_required
def index_reportes(request):
    return render(request, 'reportes/index.html')

@login_required
def reporte_inventario(request):
    return HttpResponse('Reporte de Inventario PDF')


@login_required
def reporte_auditoria_cajas(request):
    """Auditoría de cajas para administradores con filtros y detalle de sesiones cerradas."""
    if not _es_administrador_auditor(request.user):
        return HttpResponseForbidden('No tiene permiso para acceder a la auditoría de cajas.')

    sesiones = SesionCaja.objects.select_related('cajero', 'ubicacion').all()

    caja_id = request.GET.get('caja_id', '').strip()
    cajero_id = request.GET.get('cajero', '').strip()
    ubicacion_id = request.GET.get('ubicacion', '').strip()
    estado = request.GET.get('estado', '').strip()
    fecha_desde = request.GET.get('fecha_desde', '').strip()
    fecha_hasta = request.GET.get('fecha_hasta', '').strip()
    detalle_sesion_id = request.GET.get('detalle_sesion', '').strip()

    if caja_id:
        if caja_id.isdigit():
            sesiones = sesiones.filter(id=int(caja_id))
        else:
            sesiones = sesiones.none()

    if cajero_id:
        sesiones = sesiones.filter(cajero_id=cajero_id)

    if ubicacion_id:
        sesiones = sesiones.filter(ubicacion_id=ubicacion_id)

    if estado:
        sesiones = sesiones.filter(estado=estado)

    if fecha_desde:
        try:
            fecha_desde_dt = datetime.strptime(fecha_desde, '%Y-%m-%d')
            sesiones = sesiones.filter(fecha_apertura__gte=fecha_desde_dt)
        except ValueError:
            pass

    if fecha_hasta:
        try:
            from datetime import timedelta
            fecha_hasta_dt = datetime.strptime(fecha_hasta, '%Y-%m-%d')
            fecha_hasta_dt = fecha_hasta_dt + timedelta(days=1) - timedelta(seconds=1)
            sesiones = sesiones.filter(fecha_apertura__lte=fecha_hasta_dt)
        except ValueError:
            pass

    sesiones = sesiones.order_by('-fecha_apertura')

    total_sesiones = sesiones.count()
    total_abiertas = sesiones.filter(estado='ABIERTA').count()
    total_cerradas = sesiones.filter(estado='CERRADA').count()

    filtros_activos = sum([
        bool(caja_id),
        bool(cajero_id),
        bool(ubicacion_id),
        bool(estado),
        bool(fecha_desde),
        bool(fecha_hasta),
    ])

    paginator = Paginator(sesiones, 15)
    page = request.GET.get('page', 1)
    try:
        sesiones_paginadas = paginator.page(page)
    except PageNotAnInteger:
        sesiones_paginadas = paginator.page(1)
    except EmptyPage:
        sesiones_paginadas = paginator.page(paginator.num_pages)

    sesion_detalle = None
    ventas_detalle = Venta.objects.none()
    amortizaciones_detalle = AmortizacionCredito.objects.none()

    if detalle_sesion_id and detalle_sesion_id.isdigit():
        sesion_detalle = get_object_or_404(
            SesionCaja.objects.select_related('cajero', 'ubicacion'),
            pk=int(detalle_sesion_id),
        )
        if sesion_detalle.estado == 'CERRADA':
            ventas_detalle = sesion_detalle.ventas.select_related('vendedor', 'ubicacion').order_by('-fecha_elaboracion')
            amortizaciones_detalle = sesion_detalle.amortizaciones.select_related('venta', 'registrado_por').order_by('-fecha')

    query_params = request.GET.copy()
    query_params.pop('page', None)
    querystring = query_params.urlencode()

    context = {
        'sesiones': sesiones_paginadas,
        'cajeros': User.objects.filter(sesiones_caja__isnull=False).distinct().order_by('first_name', 'username'),
        'ubicaciones': PerfilUsuario.objects.filter(sesiones_caja__isnull=False).distinct().order_by('nombre_ubicacion'),
        'total_sesiones': total_sesiones,
        'total_abiertas': total_abiertas,
        'total_cerradas': total_cerradas,
        'filtros_activos': filtros_activos,
        'caja_id': caja_id,
        'cajero_id': cajero_id,
        'ubicacion_id': ubicacion_id,
        'estado': estado,
        'fecha_desde': fecha_desde,
        'fecha_hasta': fecha_hasta,
        'detalle_sesion_id': detalle_sesion_id,
        'sesion_detalle': sesion_detalle,
        'ventas_detalle': ventas_detalle,
        'amortizaciones_detalle': amortizaciones_detalle,
        'querystring': querystring,
    }
    return render(request, 'reportes/cajas/auditoria_cajas.html', context)

def _obtener_ventas_reporte(request):
    ventas = Venta.objects.select_related(
        'ubicacion', 'vendedor'
    ).prefetch_related('detalles')

    filtros = {
        'buscar': request.GET.get('buscar', '').strip(),
        'fecha_desde': request.GET.get('fecha_desde', '').strip(),
        'fecha_hasta': request.GET.get('fecha_hasta', '').strip(),
        'estado': request.GET.get('estado', '').strip(),
        'tipo_pago': request.GET.get('tipo_pago', '').strip(),
        'vendedor_id': request.GET.get('vendedor', '').strip(),
        'moneda': request.GET.get('moneda', '').strip(),
        'monto_minimo': request.GET.get('monto_minimo', '').strip(),
        'monto_maximo': request.GET.get('monto_maximo', '').strip(),
        'ordenar_por': request.GET.get('ordenar', 'fecha_desc').strip(),
    }

    if filtros['buscar']:
        ventas = ventas.filter(
            Q(codigo__icontains=filtros['buscar']) |
            Q(cliente__icontains=filtros['buscar']) |
            Q(razon_social__icontains=filtros['buscar']) |
            Q(telefono__icontains=filtros['buscar']) |
            Q(comentario__icontains=filtros['buscar'])
        )

    if filtros['fecha_desde']:
        try:
            fecha_desde_dt = datetime.strptime(filtros['fecha_desde'], '%Y-%m-%d')
            ventas = ventas.filter(fecha_elaboracion__gte=fecha_desde_dt)
        except ValueError:
            pass

    if filtros['fecha_hasta']:
        try:
            fecha_hasta_dt = datetime.strptime(filtros['fecha_hasta'], '%Y-%m-%d')
            ventas = ventas.filter(
                fecha_elaboracion__lt=fecha_hasta_dt + timedelta(days=1)
            )
        except ValueError:
            pass

    if filtros['estado']:
        ventas = ventas.filter(estado=filtros['estado'])
    if filtros['tipo_pago']:
        ventas = ventas.filter(tipo_pago=filtros['tipo_pago'])
    if filtros['vendedor_id']:
        ventas = ventas.filter(vendedor_id=filtros['vendedor_id'])
    if filtros['moneda']:
        ventas = ventas.filter(moneda=filtros['moneda'])

    if filtros['monto_minimo']:
        try:
            ventas = ventas.filter(total__gte=float(filtros['monto_minimo']))
        except ValueError:
            pass
    if filtros['monto_maximo']:
        try:
            ventas = ventas.filter(total__lte=float(filtros['monto_maximo']))
        except ValueError:
            pass

    ordenamientos = {
        'fecha_desc': '-fecha_elaboracion',
        'fecha_asc': 'fecha_elaboracion',
        'codigo': 'codigo',
        'cliente': 'cliente',
        'total_desc': '-total',
        'total_asc': 'total',
        'estado': 'estado',
    }
    ventas = ventas.order_by(ordenamientos.get(filtros['ordenar_por'], '-fecha_elaboracion'))
    return ventas, filtros


@login_required
def reporte_ventas(request):
    """Vista para reporte de ventas con filtros y análisis"""

    ventas, filtros = _obtener_ventas_reporte(request)
    buscar = filtros['buscar']
    fecha_desde = filtros['fecha_desde']
    fecha_hasta = filtros['fecha_hasta']
    estado = filtros['estado']
    tipo_pago = filtros['tipo_pago']
    vendedor_id = filtros['vendedor_id']
    moneda = filtros['moneda']
    monto_minimo = filtros['monto_minimo']
    monto_maximo = filtros['monto_maximo']
    ordenar_por = filtros['ordenar_por']
    
    # Calcular totales antes de paginar
    total_ventas = ventas.count()
    
    # Calcular totales por moneda
    ventas_bob = ventas.filter(moneda='BOB')
    ventas_usd = ventas.filter(moneda='USD')
    
    total_monto_bob = ventas_bob.aggregate(total=Sum('total'))['total'] or 0
    total_monto_usd = ventas_usd.aggregate(total=Sum('total'))['total'] or 0
    
    # Calcular totales por tipo de pago
    ventas_contado = ventas.filter(tipo_pago='contado').count()
    ventas_credito = ventas.filter(tipo_pago='credito').count()
    
    # Calcular totales por estado
    ventas_completadas = ventas.filter(estado='completada').count()
    ventas_pendientes = ventas.filter(estado='pendiente').count()
    ventas_canceladas = ventas.filter(estado='cancelada').count()
    ventas_anuladas = ventas.filter(estado='anulada').count()
    
    # Obtener datos para los selectores
    vendedores = User.objects.filter(ventas__isnull=False).distinct().order_by('first_name', 'username')
    
    # Contar filtros activos
    filtros_activos = sum([
        bool(buscar),
        bool(fecha_desde),
        bool(fecha_hasta),
        bool(estado),
        bool(tipo_pago),
        bool(vendedor_id),
        bool(moneda),
        bool(monto_minimo),
        bool(monto_maximo),
    ])
    
    # Configurar paginación (10 items por página)
    paginator = Paginator(ventas, 10)
    page = request.GET.get('page', 1)
    
    try:
        ventas_paginadas = paginator.page(page)
    except PageNotAnInteger:
        ventas_paginadas = paginator.page(1)
    except EmptyPage:
        ventas_paginadas = paginator.page(paginator.num_pages)

    query_params = request.GET.copy()
    query_params.pop('page', None)
    querystring = query_params.urlencode()
    
    context = {
        'ventas': ventas_paginadas,
        'vendedores': vendedores,
        'total_ventas': total_ventas,
        'total_monto_bob': total_monto_bob,
        'total_monto_usd': total_monto_usd,
        'ventas_contado': ventas_contado,
        'ventas_credito': ventas_credito,
        'ventas_completadas': ventas_completadas,
        'ventas_pendientes': ventas_pendientes,
        'ventas_canceladas': ventas_canceladas,
        'ventas_anuladas': ventas_anuladas,
        'filtros_activos': filtros_activos,
        # Mantener valores de filtros
        'buscar': buscar,
        'fecha_desde': fecha_desde,
        'fecha_hasta': fecha_hasta,
        'estado': estado,
        'tipo_pago': tipo_pago,
        'vendedor_id': vendedor_id,
        'moneda': moneda,
        'monto_minimo': monto_minimo,
        'monto_maximo': monto_maximo,
        'ordenar_por': ordenar_por,
        'querystring': querystring,
    }
    
    return render(request, 'reportes/ventas/ventas.html', context)


def _fila_venta_reporte(venta):
    vendedor = venta.vendedor.get_full_name() or venta.vendedor.username
    ubicacion = venta.ubicacion.nombre_ubicacion if venta.ubicacion else '-'
    ubicacion_tipo = venta.ubicacion.get_rol_display() if venta.ubicacion else '-'
    moneda = venta.moneda or '-'
    simbolo = 'Bs.' if moneda == 'BOB' else '$us'

    return [
        venta.codigo,
        venta.cliente,
        venta.razon_social or '-',
        venta.comentario or '-',
        vendedor,
        f'{ubicacion_tipo} - {ubicacion}',
        venta.fecha_elaboracion.strftime('%d/%m/%Y %H:%M'),
        venta.get_tipo_pago_display(),
        venta.get_estado_display(),
        moneda,
        f'{simbolo} {venta.descuento:.2f}',
        f'{simbolo} {venta.total:.2f}',
    ]


@login_required
def exportar_reporte_ventas(request):
    ventas, _ = _obtener_ventas_reporte(request)
    columnas = request.GET.get('columnas', '').strip()
    try:
        columnas = [int(columna) for columna in columnas.split(',') if columna.strip()]
    except ValueError:
        columnas = list(range(12))

    columnas = [columna for columna in columnas if 0 <= columna < 12]
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="reporte_ventas.csv"'
    response.write('\ufeff')
    writer = csv.writer(response, delimiter=';')
    encabezados = [
        'Código', 'Cliente', 'Razón Social', 'Comentario', 'Vendedor',
        'Ubicación', 'Fecha', 'Tipo Pago', 'Estado', 'Moneda',
        'Descuento', 'Total',
    ]
    writer.writerow([encabezados[indice] for indice in columnas])
    for venta in ventas:
        fila = _fila_venta_reporte(venta)
        writer.writerow([fila[indice] for indice in columnas])
    return response


@login_required
def datos_reporte_ventas(request):
    ventas, _ = _obtener_ventas_reporte(request)
    return JsonResponse({'filas': [_fila_venta_reporte(venta) for venta in ventas]})

@login_required
def reporte_traspasos(request):
    """Vista para reporte de traspasos entre ubicaciones"""
    from apps.traspasos.models import Traspaso, DetalleTraspaso
    
    # Obtener todos los traspasos con sus relaciones
    traspasos = Traspaso.objects.select_related(
        'origen', 'destino', 'creado_por', 'aceptado_por'
    ).prefetch_related('detalles').all()
    
    # Obtener filtros de la petición
    buscar = request.GET.get('buscar', '').strip()
    fecha_desde = request.GET.get('fecha_desde', '').strip()
    fecha_hasta = request.GET.get('fecha_hasta', '').strip()
    estado = request.GET.get('estado', '').strip()
    tipo = request.GET.get('tipo', '').strip()
    origen_id = request.GET.get('origen', '').strip()
    destino_id = request.GET.get('destino', '').strip()
    creado_por_id = request.GET.get('creado_por', '').strip()
    ordenar_por = request.GET.get('ordenar', 'fecha_desc').strip()
    
    # Aplicar filtros
    if buscar:
        traspasos = traspasos.filter(
            Q(codigo__icontains=buscar) |
            Q(comentario__icontains=buscar) |
            Q(origen__nombre_ubicacion__icontains=buscar) |
            Q(destino__nombre_ubicacion__icontains=buscar)
        )
    
    if fecha_desde:
        traspasos = traspasos.filter(fecha_creacion__gte=fecha_desde)
    
    if fecha_hasta:
        # Incluir todo el día hasta las 23:59:59
        from datetime import datetime, timedelta
        fecha_hasta_obj = datetime.strptime(fecha_hasta, '%Y-%m-%d')
        fecha_hasta_final = fecha_hasta_obj + timedelta(days=1)
        traspasos = traspasos.filter(fecha_creacion__lt=fecha_hasta_final)
    
    if estado:
        traspasos = traspasos.filter(estado=estado)
    
    if tipo:
        traspasos = traspasos.filter(tipo=tipo)
    
    if origen_id:
        traspasos = traspasos.filter(origen_id=origen_id)
    
    if destino_id:
        traspasos = traspasos.filter(destino_id=destino_id)
    
    if creado_por_id:
        traspasos = traspasos.filter(creado_por_id=creado_por_id)
    
    # Aplicar ordenamiento
    if ordenar_por == 'fecha_desc':
        traspasos = traspasos.order_by('-fecha_creacion')
    elif ordenar_por == 'fecha_asc':
        traspasos = traspasos.order_by('fecha_creacion')
    elif ordenar_por == 'codigo':
        traspasos = traspasos.order_by('codigo')
    elif ordenar_por == 'estado':
        traspasos = traspasos.order_by('estado')
    elif ordenar_por == 'tipo':
        traspasos = traspasos.order_by('tipo')
    
    # Calcular estadísticas antes de paginar
    total_traspasos = traspasos.count()
    
    # Calcular totales por estado
    traspasos_pendientes = traspasos.filter(estado='pendiente').count()
    traspasos_transito = traspasos.filter(estado='transito').count()
    traspasos_recibidos = traspasos.filter(estado='recibido').count()
    traspasos_rechazados = traspasos.filter(estado='rechazado').count()
    traspasos_cancelados = traspasos.filter(estado='cancelado').count()
    
    # Calcular totales por tipo
    traspasos_normales = traspasos.filter(tipo='normal').count()
    traspasos_devolucion = traspasos.filter(tipo='devolucion').count()
    
    # Obtener datos para los selectores
    ubicaciones_origen = PerfilUsuario.objects.filter(
        traspasos_enviados__isnull=False
    ).distinct().order_by('nombre_ubicacion')
    
    ubicaciones_destino = PerfilUsuario.objects.filter(
        traspasos_recibidos__isnull=False
    ).distinct().order_by('nombre_ubicacion')
    
    usuarios_creadores = User.objects.filter(
        traspasos_creados__isnull=False
    ).distinct().order_by('first_name', 'username')
    
    # Contar filtros activos
    filtros_activos = sum([
        bool(buscar),
        bool(fecha_desde),
        bool(fecha_hasta),
        bool(estado),
        bool(tipo),
        bool(origen_id),
        bool(destino_id),
        bool(creado_por_id),
    ])
    
    # Configurar paginación (10 items por página)
    paginator = Paginator(traspasos, 10)
    page = request.GET.get('page', 1)
    
    try:
        traspasos_paginados = paginator.page(page)
    except PageNotAnInteger:
        traspasos_paginados = paginator.page(1)
    except EmptyPage:
        traspasos_paginados = paginator.page(paginator.num_pages)

    query_params = request.GET.copy()
    query_params.pop('page', None)
    querystring = query_params.urlencode()
    
    context = {
        'traspasos': traspasos_paginados,
        'ubicaciones_origen': ubicaciones_origen,
        'ubicaciones_destino': ubicaciones_destino,
        'usuarios_creadores': usuarios_creadores,
        'total_traspasos': total_traspasos,
        'traspasos_pendientes': traspasos_pendientes,
        'traspasos_transito': traspasos_transito,
        'traspasos_recibidos': traspasos_recibidos,
        'traspasos_rechazados': traspasos_rechazados,
        'traspasos_cancelados': traspasos_cancelados,
        'traspasos_normales': traspasos_normales,
        'traspasos_devolucion': traspasos_devolucion,
        'filtros_activos': filtros_activos,
        # Mantener valores de filtros
        'buscar': buscar,
        'fecha_desde': fecha_desde,
        'fecha_hasta': fecha_hasta,
        'estado': estado,
        'tipo': tipo,
        'origen_id': origen_id,
        'destino_id': destino_id,
        'creado_por_id': creado_por_id,
        'ordenar_por': ordenar_por,
        'querystring': querystring,
    }
    
    return render(request, 'reportes/traspasos/traspasos.html', context)

@login_required
def reporte_contenedores(request):
    """Vista para reporte de contenedores y productos"""
    
    # Obtener todos los productos con sus relaciones en contenedores
    productos_contenedores = ProductoContenedor.objects.filter(
        contenedor__activo=True,
    ).select_related(
        'producto', 'producto__categoria', 'contenedor'
    )
    
    # Obtener filtros de la petición
    buscar = request.GET.get('buscar', '').strip()
    contenedor_id = request.GET.get('contenedor', '').strip()
    categoria_id = request.GET.get('categoria', '').strip()
    proveedor = request.GET.get('proveedor', '').strip()
    estado = request.GET.get('estado', '').strip()
    fecha_desde = request.GET.get('fecha_desde', '').strip()
    fecha_hasta = request.GET.get('fecha_hasta', '').strip()
    ordenar_por = request.GET.get('ordenar', 'producto').strip()
    stock_minimo = request.GET.get('stock_minimo', '').strip()
    
    # Aplicar filtros
    if buscar:
        productos_contenedores = productos_contenedores.filter(
            Q(producto__nombre__icontains=buscar) |
            Q(producto__codigo__icontains=buscar) |
            Q(contenedor__nombre__icontains=buscar) |
            Q(contenedor__proveedor__icontains=buscar)
        )
    
    if contenedor_id:
        productos_contenedores = productos_contenedores.filter(contenedor_id=contenedor_id)
    
    if categoria_id:
        productos_contenedores = productos_contenedores.filter(producto__categoria_id=categoria_id)
    
    if proveedor:
        productos_contenedores = productos_contenedores.filter(contenedor__proveedor__icontains=proveedor)
    
    if fecha_desde:
        try:
            fecha_desde_dt = datetime.strptime(fecha_desde, '%Y-%m-%d')
            productos_contenedores = productos_contenedores.filter(fecha_creacion__gte=fecha_desde_dt)
        except ValueError:
            pass
    
    if fecha_hasta:
        try:
            fecha_hasta_dt = datetime.strptime(fecha_hasta, '%Y-%m-%d')
            productos_contenedores = productos_contenedores.filter(fecha_creacion__lte=fecha_hasta_dt)
        except ValueError:
            pass
    
    if stock_minimo:
        try:
            stock_min = int(stock_minimo)
            productos_contenedores = productos_contenedores.filter(cantidad__gte=stock_min)
        except ValueError:
            pass
    
    # Aplicar ordenamiento
    if ordenar_por == 'producto':
        productos_contenedores = productos_contenedores.order_by('producto__nombre')
    elif ordenar_por == 'codigo':
        productos_contenedores = productos_contenedores.order_by('producto__codigo')
    elif ordenar_por == 'contenedor':
        productos_contenedores = productos_contenedores.order_by('contenedor__nombre')
    elif ordenar_por == 'proveedor':
        productos_contenedores = productos_contenedores.order_by('contenedor__proveedor')
    elif ordenar_por == 'stock_desc':
        productos_contenedores = productos_contenedores.order_by('-cantidad')
    elif ordenar_por == 'stock_asc':
        productos_contenedores = productos_contenedores.order_by('cantidad')
    elif ordenar_por == 'fecha_desc':
        productos_contenedores = productos_contenedores.order_by('-fecha_actualizacion')
    elif ordenar_por == 'fecha_asc':
        productos_contenedores = productos_contenedores.order_by('fecha_actualizacion')
    
    # Preparar datos con estado de stock
    items_reporte = []
    for pc in productos_contenedores:
        producto = pc.producto
        
        # Determinar estado de stock
        if producto.stock_critico and pc.cantidad <= producto.stock_critico:
            estado_stock = 'critico'
        elif producto.stock_bajo and pc.cantidad <= producto.stock_bajo:
            estado_stock = 'bajo'
        else:
            estado_stock = 'normal'
        
        # Filtrar por estado si está seleccionado
        if estado and estado_stock != estado:
            continue
        
        items_reporte.append({
            'producto': producto,
            'contenedor': pc.contenedor,
            'cantidad': pc.cantidad,
            'cantidad_recibida': pc.cantidad_recibida,
            'estado': estado_stock,
            'fecha_actualizacion': pc.fecha_actualizacion,
        })
    
    # Obtener todos los contenedores y categorías para los filtros
    contenedores = Contenedor.objects.filter(activo=True).order_by('nombre')
    categorias = Categoria.objects.filter(activo=True).order_by('nombre')
    proveedores = Contenedor.objects.filter(activo=True).values_list('proveedor', flat=True).distinct().order_by('proveedor')
    
    # Calcular totales
    total_items = len(items_reporte)
    total_unidades = sum(item['cantidad'] for item in items_reporte)
    total_contenedores = contenedores.count()
    
    # Contar filtros activos
    filtros_activos = sum([
        bool(buscar),
        bool(contenedor_id),
        bool(categoria_id),
        bool(proveedor),
        bool(estado),
        bool(fecha_desde),
        bool(fecha_hasta),
        bool(stock_minimo),
    ])
    
    # Configurar paginación (10 items por página)
    paginator = Paginator(items_reporte, 10)
    page = request.GET.get('page', 1)
    
    try:
        items_paginados = paginator.page(page)
    except PageNotAnInteger:
        items_paginados = paginator.page(1)
    except EmptyPage:
        items_paginados = paginator.page(paginator.num_pages)

    query_params = request.GET.copy()
    query_params.pop('page', None)
    querystring = query_params.urlencode()
    
    context = {
        'items_reporte': items_paginados,
        'items_reporte_completo': items_reporte,
        'contenedores': contenedores,
        'categorias': categorias,
        'proveedores': proveedores,
        'total_items': total_items,
        'total_unidades': total_unidades,
        'total_contenedores': total_contenedores,
        'filtros_activos': filtros_activos,
        # Mantener valores de filtros
        'buscar': buscar,
        'contenedor_id': contenedor_id,
        'categoria_id': categoria_id,
        'proveedor': proveedor,
        'estado': estado,
        'fecha_desde': fecha_desde,
        'fecha_hasta': fecha_hasta,
        'ordenar_por': ordenar_por,
        'stock_minimo': stock_minimo,
        'querystring': querystring,
    }
    
    return render(request, 'reportes/contenedores/contenedores.html', context)


@login_required
def exportar_reporte_contenedores(request):
    """Exporta todos los registros filtrados del reporte con formato Excel e imágenes."""
    items = ProductoContenedor.objects.filter(
        contenedor__activo=True,
    ).select_related('producto', 'producto__categoria', 'contenedor')

    buscar = request.GET.get('buscar', '').strip()
    contenedor_id = request.GET.get('contenedor', '').strip()
    categoria_id = request.GET.get('categoria', '').strip()
    proveedor = request.GET.get('proveedor', '').strip()
    estado = request.GET.get('estado', '').strip()
    fecha_desde = request.GET.get('fecha_desde', '').strip()
    fecha_hasta = request.GET.get('fecha_hasta', '').strip()
    stock_minimo = request.GET.get('stock_minimo', '').strip()
    ordenar_por = request.GET.get('ordenar', 'producto').strip()

    if buscar:
        items = items.filter(
            Q(producto__nombre__icontains=buscar)
            | Q(producto__codigo__icontains=buscar)
            | Q(contenedor__nombre__icontains=buscar)
            | Q(contenedor__proveedor__icontains=buscar)
        )
    if contenedor_id:
        items = items.filter(contenedor_id=contenedor_id)
    if categoria_id:
        items = items.filter(producto__categoria_id=categoria_id)
    if proveedor:
        items = items.filter(contenedor__proveedor__icontains=proveedor)
    if fecha_desde:
        try:
            desde = datetime.strptime(fecha_desde, '%Y-%m-%d').date()
            items = items.filter(fecha_creacion__date__gte=desde)
        except ValueError:
            pass
    if fecha_hasta:
        try:
            hasta = datetime.strptime(fecha_hasta, '%Y-%m-%d').date()
            items = items.filter(fecha_creacion__date__lte=hasta)
        except ValueError:
            pass
    if stock_minimo:
        try:
            items = items.filter(cantidad__gte=int(stock_minimo))
        except ValueError:
            pass

    ordenamientos = {
        'producto': 'producto__nombre',
        'codigo': 'producto__codigo',
        'contenedor': 'contenedor__nombre',
        'proveedor': 'contenedor__proveedor',
        'stock_desc': '-cantidad',
        'stock_asc': 'cantidad',
        'fecha_desc': '-fecha_actualizacion',
        'fecha_asc': 'fecha_actualizacion',
    }
    items = items.order_by(ordenamientos.get(ordenar_por, 'producto__nombre'))

    filas = []
    for item in items:
        if item.producto.stock_critico and item.cantidad <= item.producto.stock_critico:
            estado_item = 'critico'
        elif item.producto.stock_bajo and item.cantidad <= item.producto.stock_bajo:
            estado_item = 'bajo'
        else:
            estado_item = 'normal'
        if estado and estado_item != estado:
            continue
        filas.append((item, estado_item))

    columnas = [int(valor) for valor in request.GET.get('columnas', '0,1,2,3,4,5,6,7,8,9,10').split(',') if valor.isdigit()]
    columnas = [col for col in columnas if 0 <= col <= 10]
    if not columnas:
        return HttpResponse('Seleccione al menos una columna.', status=400)

    encabezados = {
        0: 'Foto', 1: 'Código', 2: 'Producto', 3: 'Descripción',
        4: 'Contenedor', 5: 'Proveedor', 6: 'Precio unidad',
        7: 'Precio caja', 8: 'Recibido', 9: 'Estado', 10: 'Actualizado',
    }
    wb = Workbook()
    ws = wb.active
    ws.title = 'Reporte Contenedores'
    ws.sheet_view.showGridLines = False
    ws.freeze_panes = 'A5'
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.page_margins.left = 0.25
    ws.page_margins.right = 0.25

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(columnas))
    ws['A1'] = 'REPORTE DE CONTENEDORES Y PRODUCTOS'
    ws['A1'].font = Font(size=16, bold=True, color='FFFFFF')
    ws['A1'].fill = PatternFill('solid', fgColor='176B55')
    ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[1].height = 32
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(columnas))
    ws['A2'] = f'Generado: {datetime.now().strftime("%d/%m/%Y %H:%M")}  |  Registros: {len(filas)}'
    ws['A2'].font = Font(size=10, italic=True, color='44546A')
    ws['A2'].alignment = Alignment(horizontal='center')

    for col_num, original_col in enumerate(columnas, start=1):
        celda = ws.cell(row=4, column=col_num, value=encabezados[original_col])
        celda.fill = PatternFill('solid', fgColor='176B55')
        celda.font = Font(bold=True, color='FFFFFF')
        celda.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    ws.row_dimensions[4].height = 28

    anchos_base = {
        0: 12, 1: 16, 2: 30, 3: 42, 4: 24, 5: 24,
        6: 17, 7: 17, 8: 15, 9: 15, 10: 21,
    }
    borde = Border(
        left=Side(style='thin', color='D8E5DF'),
        right=Side(style='thin', color='D8E5DF'),
        top=Side(style='thin', color='D8E5DF'),
        bottom=Side(style='thin', color='D8E5DF'),
    )
    cache_imagenes = {}

    for numero_fila, (item, estado_item) in enumerate(filas, start=5):
        producto = item.producto
        valores = {
            0: '',
            1: producto.codigo,
            2: producto.nombre,
            3: producto.descripcion or 'Sin descripción',
            4: item.contenedor.nombre,
            5: item.contenedor.proveedor,
            6: producto.precio_unidad,
            7: producto.precio_caja,
            8: item.cantidad_recibida,
            9: estado_item.capitalize(),
            10: item.fecha_actualizacion.strftime('%d/%m/%Y %H:%M') if item.fecha_actualizacion else '',
        }
        for col_num, original_col in enumerate(columnas, start=1):
            celda = ws.cell(row=numero_fila, column=col_num, value=valores[original_col])
            celda.border = borde
            celda.alignment = Alignment(vertical='center', wrap_text=True)
            if original_col in (6, 7):
                celda.number_format = '"Bs." #,##0.00'

        if 0 in columnas:
            foto = producto.foto
            if foto:
                clave = foto.name
                if clave not in cache_imagenes:
                    try:
                        with foto.open('rb') as archivo:
                            imagen = PilImage.open(BytesIO(archivo.read())).convert('RGB')
                        imagen.thumbnail((96, 96), PilImage.Resampling.LANCZOS)
                        miniatura = BytesIO()
                        imagen.save(miniatura, format='JPEG', quality=68, optimize=True)
                        cache_imagenes[clave] = miniatura.getvalue()
                    except Exception:
                        cache_imagenes[clave] = None
                datos_imagen = cache_imagenes[clave]
                if datos_imagen:
                    imagen_excel = ExcelImage(BytesIO(datos_imagen))
                    imagen_excel.width = 68
                    imagen_excel.height = 68
                    col_foto = columnas.index(0) + 1
                    ws.add_image(imagen_excel, f'{ws.cell(row=numero_fila, column=col_foto).column_letter}{numero_fila}')

        ws.row_dimensions[numero_fila].height = 58 if 0 in columnas else 36
        color_estado = {'critico': 'FCE4D6', 'bajo': 'FFF2CC'}.get(estado_item)
        if color_estado:
            for celda in ws[numero_fila]:
                celda.fill = PatternFill('solid', fgColor=color_estado)

    for col_num, original_col in enumerate(columnas, start=1):
        ws.column_dimensions[ws.cell(row=4, column=col_num).column_letter].width = anchos_base[original_col]
    if filas:
        ws.auto_filter.ref = f'A4:{ws.cell(row=4, column=len(columnas)).column_letter}{len(filas) + 4}'

    salida = BytesIO()
    wb.save(salida)
    response = HttpResponse(
        salida.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="reporte_contenedores_{date.today().isoformat()}.xlsx"'
    return response
