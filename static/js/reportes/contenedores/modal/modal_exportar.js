/**
 * modal_exportar.js - Lógica para el modal de exportación de contenedores
 * Gestiona la selección de columnas y la exportación a CSV/Excel
 */

document.addEventListener('DOMContentLoaded', function() {
    // Configurar listeners para checkboxes de columnas cuando el modal exista
    const configurarCheckboxes = function() {
        const checkboxesColumnas = document.querySelectorAll('.columna-exportar');
        const checkboxTodas = document.getElementById('colTodas');
        
        if (checkboxesColumnas.length > 0 && checkboxTodas) {
            // Remover listeners anteriores si existen
            checkboxesColumnas.forEach(checkbox => {
                const newCheckbox = checkbox.cloneNode(true);
                checkbox.parentNode.replaceChild(newCheckbox, checkbox);
            });
            
            // Agregar nuevos listeners
            document.querySelectorAll('.columna-exportar').forEach(checkbox => {
                checkbox.addEventListener('change', function() {
                    actualizarCheckboxTodas();
                });
            });
            
            // Inicializar estado del checkbox "Seleccionar Todas"
            actualizarCheckboxTodas();
        }
    };
    
    // Listener para cuando se abre el modal
    if (typeof $ !== 'undefined') {
        $('#modalExportar').on('shown.bs.modal', function() {
            configurarCheckboxes();
        });
        
        // Listener para cuando se cierra el modal
        $('#modalExportar').on('hidden.bs.modal', function() {
            // Restaurar foco al botón de exportar
            const botonExportar = document.querySelector('.btn-accion.btn-exportar');
            if (botonExportar) {
                setTimeout(() => botonExportar.focus(), 100);
            }
        });
    } else {
        // Para Bootstrap 5 sin jQuery
        const modalElement = document.getElementById('modalExportar');
        if (modalElement) {
            modalElement.addEventListener('shown.bs.modal', function() {
                configurarCheckboxes();
            });
            
            modalElement.addEventListener('hidden.bs.modal', function() {
                // Restaurar foco al botón de exportar
                const botonExportar = document.querySelector('.btn-accion.btn-exportar');
                if (botonExportar) {
                    setTimeout(() => botonExportar.focus(), 100);
                }
            });
        }
    }
});

/**
 * Seleccionar o deseleccionar todas las columnas
 */
function seleccionarTodasColumnas(checked) {
    const checkboxes = document.querySelectorAll('.columna-exportar');
    checkboxes.forEach(checkbox => {
        checkbox.checked = checked;
    });
}

/**
 * Actualizar el estado del checkbox "Seleccionar Todas"
 */
function actualizarCheckboxTodas() {
    const checkboxes = document.querySelectorAll('.columna-exportar');
    const checkboxTodas = document.getElementById('colTodas');
    
    if (!checkboxTodas || checkboxes.length === 0) return;
    
    const todasSeleccionadas = Array.from(checkboxes).every(cb => cb.checked);
    const algunaSeleccionada = Array.from(checkboxes).some(cb => cb.checked);
    
    checkboxTodas.checked = todasSeleccionadas;
    checkboxTodas.indeterminate = !todasSeleccionadas && algunaSeleccionada;
}

/**
 * Confirmar y ejecutar la exportación con las columnas seleccionadas
 */
function confirmarExportacion() {
    // Obtener columnas seleccionadas
    const checkboxes = document.querySelectorAll('.columna-exportar:checked');
    
    if (checkboxes.length === 0) {
        alert('Por favor, selecciona al menos una columna para exportar.');
        return;
    }
    
    // Obtener los índices de las columnas seleccionadas
    const columnasSeleccionadas = Array.from(checkboxes).map(cb => parseInt(cb.value));
    
    // Cerrar el modal de forma segura
    const modal = document.getElementById('modalExportar');
    if (modal) {
        // Intentar con jQuery/Bootstrap primero
        if (typeof $ !== 'undefined' && $.fn.modal) {
            $('#modalExportar').modal('hide');
        } else if (typeof bootstrap !== 'undefined') {
            // Bootstrap 5 nativo
            const bsModal = bootstrap.Modal.getInstance(modal);
            if (bsModal) {
                bsModal.hide();
            }
        } else {
            // Fallback manual
            modal.classList.remove('show');
            modal.style.display = 'none';
            modal.setAttribute('aria-hidden', 'true');
            modal.removeAttribute('aria-modal');
            document.body.classList.remove('modal-open');
            
            // Remover backdrop si existe
            const backdrop = document.querySelector('.modal-backdrop');
            if (backdrop) {
                backdrop.remove();
            }
        }
    }
    
    // Ejecutar la exportación con un pequeño delay para evitar problemas de foco
    setTimeout(() => {
        exportarTablaContenedores(columnasSeleccionadas);
    }, 300);
}

/**
 * Exportar tabla de contenedores a Excel/CSV
 * Usa punto y coma (;) como separador para mejor compatibilidad con Excel en español
 */
function exportarTablaContenedores(columnasSeleccionadas = null) {
    if (!columnasSeleccionadas) {
        columnasSeleccionadas = Array.from(document.querySelectorAll('.columna-exportar:checked'))
            .map(checkbox => Number.parseInt(checkbox.value, 10));
    }

    const parametros = new URLSearchParams(window.location.search);
    parametros.delete('page');

    const formularioFiltros = document.getElementById('filtrosForm');
    if (formularioFiltros) {
        for (const [nombre, valor] of new FormData(formularioFiltros).entries()) {
            parametros.set(nombre, valor);
        }
    }
    parametros.set('columnas', columnasSeleccionadas.join(','));

    if (typeof Swal !== 'undefined') {
        Swal.fire({
            title: 'Preparando Excel',
            text: 'Se exportarán todos los registros que coinciden con los filtros, incluidas las fotos seleccionadas.',
            allowOutsideClick: false,
            didOpen: () => Swal.showLoading()
        });
    }

    fetch(`/reportes/contenedores/exportar/?${parametros.toString()}`, {
        method: 'GET',
        credentials: 'same-origin'
    })
        .then(async response => {
            if (!response.ok) {
                const detalle = await response.text();
                throw new Error(detalle || 'No se pudo generar el Excel.');
            }

            const archivo = await response.blob();
            const encabezado = response.headers.get('Content-Disposition') || '';
            const coincidencia = encabezado.match(/filename="?([^";]+)"?/i);
            const nombreArchivo = coincidencia
                ? coincidencia[1]
                : `reporte_contenedores_${new Date().toISOString().slice(0, 10)}.xlsx`;
            const url = URL.createObjectURL(archivo);
            const enlace = document.createElement('a');
            enlace.href = url;
            enlace.download = nombreArchivo;
            document.body.appendChild(enlace);
            enlace.click();
            enlace.remove();
            setTimeout(() => URL.revokeObjectURL(url), 1000);

            if (typeof Swal !== 'undefined') {
                Swal.fire({
                    icon: 'success',
                    title: 'Excel listo',
                    text: 'El archivo incluye todos los resultados filtrados y las fotos disponibles.',
                    timer: 2500,
                    showConfirmButton: false
                });
            }
        })
        .catch(error => {
            console.error('Error al exportar reporte de contenedores:', error);
            if (typeof Swal !== 'undefined') {
                Swal.fire({ icon: 'error', title: 'Error al exportar', text: error.message });
            } else {
                alert(error.message);
            }
        });
}
