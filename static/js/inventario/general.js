// JavaScript específico para Inventario General

document.addEventListener('DOMContentLoaded', function() {
    restaurarFocoBuscadorNormalSiCorresponde();
    restaurarFocoBuscadorSiCorresponde();
    // Sincronizar cambio de pestañas con visibilidad de tablas
    const tabNormal = document.querySelector('a[href="#filtros-normales"]');
    const tabAvanzado = document.querySelector('a[href="#filtros-avanzados"]');
    const tablaNormal = document.getElementById('tabla-normal');
    const tablaAvanzada = document.getElementById('tabla-avanzada');
    
    if (tabNormal && tabAvanzado && tablaNormal && tablaAvanzada) {
        tabNormal.addEventListener('click', function() {
            tablaNormal.classList.remove('tabla-oculta');
            tablaNormal.classList.add('tabla-visible');
            tablaAvanzada.classList.remove('tabla-visible');
            tablaAvanzada.classList.add('tabla-oculta');
        });
        
        tabAvanzado.addEventListener('click', function() {
            tablaNormal.classList.remove('tabla-visible');
            tablaNormal.classList.add('tabla-oculta');
            tablaAvanzada.classList.remove('tabla-oculta');
            tablaAvanzada.classList.add('tabla-visible');
        });
    }
    
    // Obtener los formularios
    const filtrosFormNormal = document.getElementById('filtrosFormNormal');
    const filtrosFormAvanzado = document.getElementById('filtrosFormAvanzado');
    const rolFiltro = document.getElementById('rolFiltro');
    const ubicacionFiltro = document.getElementById('ubicacionFiltro');
    const inputBuscarAvanzado = filtrosFormAvanzado ? filtrosFormAvanzado.querySelector('input[name="buscar"]') : null;
    const inputBuscarNormal = filtrosFormNormal ? filtrosFormNormal.querySelector('input[name="buscar"]') : null;
    
    // Cargar ubicaciones si ya hay un rol seleccionado al cargar la página
    if (rolFiltro && rolFiltro.value) {
        const seleccionInicial = ubicacionFiltro ? (ubicacionFiltro.dataset.selected || '') : '';
        cargarUbicacionesPorRol(rolFiltro.value, seleccionInicial);
    }
    
    // Evento para cuando cambia el rol
    if (rolFiltro) {
        rolFiltro.addEventListener('change', function() {
            const rol = this.value;
            
            if (rol) {
                // Habilitar select de ubicación y cargar opciones
                ubicacionFiltro.disabled = false;
                cargarUbicacionesPorRol(rol);
            } else {
                // Deshabilitar select de ubicación y limpiar
                ubicacionFiltro.disabled = true;
                ubicacionFiltro.innerHTML = '<option value="">Seleccione primero un rol</option>';
            }
            
            // Enviar formulario cuando cambia el rol
            filtrosFormNormal.submit();
        });
    }
    
    // Aplicar filtros en tiempo real para formulario normal
    if (filtrosFormNormal) {
        const campos = filtrosFormNormal.querySelectorAll('select');
        
        campos.forEach(campo => {
            campo.addEventListener('change', function() {
                // Solo enviar si se ha seleccionado ubicación (o si se limpia)
                filtrosFormNormal.submit();
            });
        });

        if (inputBuscarNormal) {
            let timeoutId;
            inputBuscarNormal.addEventListener('input', function() {
                clearTimeout(timeoutId);
                timeoutId = setTimeout(() => {
                    marcarAutofocusBuscadorNormal();
                    filtrosFormNormal.submit();
                }, 500);
            });
        }
    }
    
    // Aplicar filtros en tiempo real para formulario avanzado
    if (filtrosFormAvanzado) {
        const campos = filtrosFormAvanzado.querySelectorAll('input, select');
        
        campos.forEach(campo => {
            // Para inputs de texto, usar evento 'input' con debounce
            if (campo.type === 'text') {
                let timeoutId;
                campo.addEventListener('input', function() {
                    clearTimeout(timeoutId);
                    timeoutId = setTimeout(() => {
                        if (inputBuscarAvanzado) {
                            marcarAutofocusBuscador();
                        }
                        filtrosFormAvanzado.submit();
                    }, 500); // Esperar 500ms después de que el usuario deje de escribir
                });
            } else {
                // Para selects y números, aplicar inmediatamente
                campo.addEventListener('change', function() {
                    filtrosFormAvanzado.submit();
                });
            }
        });
    }

});

function marcarAutofocusBuscadorNormal() {
    try {
        sessionStorage.setItem('inventario_general_autofocus_buscar_normal', '1');
    } catch (e) {
        // noop
    }
}

function restaurarFocoBuscadorNormalSiCorresponde() {
    let debeEnfocar = false;
    try {
        debeEnfocar = sessionStorage.getItem('inventario_general_autofocus_buscar_normal') === '1';
    } catch (e) {
        debeEnfocar = false;
    }

    if (!debeEnfocar) return;

    try {
        sessionStorage.removeItem('inventario_general_autofocus_buscar_normal');
    } catch (e) {
        // noop
    }

    const form = document.getElementById('filtrosFormNormal');
    const inputBuscar = form ? form.querySelector('input[name="buscar"]') : null;
    if (!inputBuscar) return;

    inputBuscar.focus();
    const valor = inputBuscar.value || '';
    inputBuscar.setSelectionRange(valor.length, valor.length);
}

function marcarAutofocusBuscador() {
    try {
        sessionStorage.setItem('inventario_general_autofocus_buscar', '1');
    } catch (e) {
        // noop
    }
}

function restaurarFocoBuscadorSiCorresponde() {
    let debeEnfocar = false;
    try {
        debeEnfocar = sessionStorage.getItem('inventario_general_autofocus_buscar') === '1';
    } catch (e) {
        debeEnfocar = false;
    }

    if (!debeEnfocar) return;

    try {
        sessionStorage.removeItem('inventario_general_autofocus_buscar');
    } catch (e) {
        // noop
    }

    const form = document.getElementById('filtrosFormAvanzado');
    const inputBuscar = form ? form.querySelector('input[name="buscar"]') : null;
    if (!inputBuscar) return;

    inputBuscar.focus();
    const valor = inputBuscar.value || '';
    inputBuscar.setSelectionRange(valor.length, valor.length);
}

/**
 * Cargar ubicaciones según el rol seleccionado
 */
function cargarUbicacionesPorRol(rol, ubicacionSeleccionada = '') {
    const ubicacionFiltro = document.getElementById('ubicacionFiltro');
    
    if (!rol) {
        ubicacionFiltro.innerHTML = '<option value="">Seleccione primero un rol</option>';
        return;
    }
    
    // Mostrar loading
    ubicacionFiltro.innerHTML = '<option value="">Cargando...</option>';
    
    // Hacer petición AJAX
    fetch(`/inventario/ajax/ubicaciones-por-rol/?rol=${rol}`)
        .then(response => response.json())
        .then(data => {
            // Limpiar select
            ubicacionFiltro.innerHTML = '<option value="">Todas las ubicaciones</option>';
            
            // Agregar opciones
            if (data.ubicaciones && data.ubicaciones.length > 0) {
                data.ubicaciones.forEach(ubicacion => {
                    const option = document.createElement('option');
                    option.value = ubicacion.id;
                    option.textContent = ubicacion.nombre;
                    
                    // Seleccionar si es la ubicación actual
                    if (ubicacionSeleccionada && ubicacion.id == ubicacionSeleccionada) {
                        option.selected = true;
                    }
                    
                    ubicacionFiltro.appendChild(option);
                });
            } else {
                ubicacionFiltro.innerHTML = '<option value="">No hay ubicaciones disponibles</option>';
            }
        })
        .catch(error => {
            console.error('Error al cargar ubicaciones:', error);
            ubicacionFiltro.innerHTML = '<option value="">Error al cargar</option>';
        });
}

/**
 * Función para exportar tabla a Excel/CSV
 */
function exportarTabla() {
    const tablaNormal = document.getElementById('tabla-normal');
    const tablaAvanzada = document.getElementById('tabla-avanzada');

    let vistaExportacion = 'normal';
    if (tablaAvanzada && tablaAvanzada.classList.contains('tabla-visible')) {
        vistaExportacion = 'avanzada';
    }

    const parametros = new URLSearchParams(window.location.search);
    parametros.delete('page');
    parametros.set('vista_exportacion', vistaExportacion);

    if (typeof Swal !== 'undefined') {
        Swal.fire({
            title: 'Preparando Excel',
            text: 'Se están incluyendo todos los resultados según los filtros activos y las fotografías.',
            allowOutsideClick: false,
            didOpen: () => Swal.showLoading()
        });
    }

    fetch(`/inventario/general/exportar/?${parametros.toString()}`, {
        method: 'GET',
        credentials: 'same-origin'
    })
        .then(async response => {
            if (!response.ok) {
                throw new Error('No se pudo generar el archivo Excel');
            }
            const blob = await response.blob();
            const nombre = `inventario_${vistaExportacion}_${new Date().toISOString().split('T')[0]}.xlsx`;
            const url = URL.createObjectURL(blob);
            const link = document.createElement('a');
            link.href = url;
            link.download = nombre;
            document.body.appendChild(link);
            link.click();
            link.remove();
            URL.revokeObjectURL(url);

            if (typeof Swal !== 'undefined') {
                Swal.fire({
                    icon: 'success',
                    title: 'Excel listo',
                    text: 'El archivo contiene todos los resultados filtrados y las fotografías disponibles.',
                    timer: 2200,
                    showConfirmButton: false
                });
            }
        })
        .catch(error => {
            console.error(error);
            if (typeof Swal !== 'undefined') {
                Swal.fire({ icon: 'error', title: 'Error', text: error.message });
            } else {
                alert(error.message);
            }
        });
}

/**
 * Función para limpiar todos los filtros
 */
function limpiarFiltros() {
    window.location.href = window.location.pathname;
}
