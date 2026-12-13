

from django.contrib import messages
from django.contrib.auth import (
    authenticate,
    login,
    logout,
    update_session_auth_hash,
)
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import models, transaction
from django.http import HttpRequest
from django.shortcuts import get_object_or_404, render, redirect

from inventario.models import Insumo
from despachos.models import OrdenTiro, Despacho
from reportes.models import Auditoria, Notificacion

from .models import Usuario, Rol
from .decorators import rol_requerido
from .forms import (
    UsuarioForm,
    RolForm,
    UsuarioEditarForm,
    PerfilUsuarioForm,
    CambiarPasswordForm,
)


# ==========================================================
# INICIO DE SESIÓN Y REDIRECCIÓN SEGÚN EL ROL
# ==========================================================

def login_view(request: HttpRequest):

    if request.method == 'POST':

        username = request.POST.get('username')
        password = request.POST.get('password')

        # Autenticar las credenciales del usuario.
        user = authenticate(
            request,
            username=username,
            password=password
        )

        # Verificar que la cuenta se encuentre habilitada.
        if (
            user is not None
            and user.rol_id is not None
            and user.is_active
            and user.estado
        ):

            login(request, user)

            # Obtener el rol y eliminar espacios innecesarios.
            rol_actual = user.rol.nombre_rol.strip()

            # ==============================================
            # ADMINISTRACIÓN GENERAL
            # ==============================================

            if rol_actual == 'Administrador':
                return redirect('dashboard')

            # ==============================================
            # BODEGA
            # ==============================================

            elif rol_actual == 'Bodeguero':
                return redirect('panel_bodeguero')

            # ==============================================
            # PERFORISTAS
            # ==============================================

            elif rol_actual == 'Perforista':
                return redirect('panel_perforista')

            # ==============================================
            # POLVORÍN
            # ==============================================

            elif rol_actual == 'Polvorinero':
                return redirect('panel_polvorin')

            # ==============================================
            # DESPACHADOR
            # ==============================================

            elif rol_actual == 'Despachador':
                return redirect('panel_despachador')

            # ==============================================
            # OPERADOR DE LOCOMOTORA
            # ==============================================

            elif rol_actual == 'Locomotora':
                return redirect('locomotora:panel')

            # ==============================================
            # ENCARGADO DE MINA
            # ==============================================

            elif rol_actual == 'Encargado':
                return redirect('mis_ingresos')

            # ==============================================
            # TRABAJADORES
            # ==============================================

            elif rol_actual == 'Trabajador':
                return redirect('mis_ingresos')

            # Redirección predeterminada.
            return redirect('mis_ingresos')

        else:

            messages.error(
                request,
                'Usuario o contraseña incorrectos.'
            )

    return render(request, 'login.html')
@login_required
@rol_requerido(['Administrador'])
def dashboard(request: HttpRequest):

    total_usuarios = Usuario.objects.count()
    total_insumos = Insumo.objects.count()
    total_ordenes = OrdenTiro.objects.count()
    total_despachos = Despacho.objects.count()

    ordenes_pendientes = OrdenTiro.objects.filter(
        estado='PENDIENTE'
    ).count()

    ordenes_despachadas = OrdenTiro.objects.filter(
        estado='DESPACHADA'
    ).count()

    ordenes_rechazadas = OrdenTiro.objects.filter(
        estado='RECHAZADA'
    ).count()

    stock_bajo = Insumo.objects.filter(
        stock__lte=models.F('stock_minimo')
    ).count()

    ultimas_ordenes = OrdenTiro.objects.all().order_by(
        '-fecha_orden'
    )[:5]

    ultimos_despachos = Despacho.objects.all().order_by(
        '-fecha_despacho'
    )[:5]

    notificaciones = Notificacion.objects.filter(
        usuario=request.user
    ).order_by('-fecha')[:5]

    total_notificaciones = Notificacion.objects.filter(
        usuario=request.user,
        estado=False
    ).count()

    tiempos_despacho = []
    tiempos_entrega = []

    for orden in OrdenTiro.objects.all():

        despacho = Despacho.objects.filter(
            orden_tiro=orden
        ).first()

        if despacho:

            diferencia = despacho.fecha_despacho - orden.fecha_orden

            tiempos_despacho.append(
                diferencia.total_seconds() / 60
            )

            try:
                entrega = despacho.entregapolvorin

                diferencia_entrega = (
                    entrega.fecha_entrega -
                    despacho.fecha_despacho
                )

                tiempos_entrega.append(
                    diferencia_entrega.total_seconds() / 60
                )

            except:
                pass

    promedio_despacho = 0
    promedio_entrega = 0

    if tiempos_despacho:
        promedio_despacho = round(
            sum(tiempos_despacho) / len(tiempos_despacho),
            2
        )

    if tiempos_entrega:
        promedio_entrega = round(
            sum(tiempos_entrega) / len(tiempos_entrega),
            2
        )

    context = {
        'total_usuarios': total_usuarios,
        'total_insumos': total_insumos,
        'total_ordenes': total_ordenes,
        'total_despachos': total_despachos,

        'ordenes_pendientes': ordenes_pendientes,
        'ordenes_despachadas': ordenes_despachadas,
        'ordenes_rechazadas': ordenes_rechazadas,

        'stock_bajo': stock_bajo,

        'promedio_despacho': promedio_despacho,
        'promedio_entrega': promedio_entrega,

        'ultimas_ordenes': ultimas_ordenes,
        'ultimos_despachos': ultimos_despachos,

        'notificaciones': notificaciones,
        'total_notificaciones': total_notificaciones,
    }

    return render(request, 'dashboard.html', context)

def logout_view(request: HttpRequest):
    logout(request)
    return redirect('login')

@login_required
@rol_requerido(['Administrador'])
def lista_usuarios(request):
    buscar = request.GET.get('buscar')

    usuarios = Usuario.objects.select_related('rol').order_by('last_name', 'first_name', 'pk')

    if buscar:
        from django.db.models import Q

        buscar = buscar.strip()

        for termino in buscar.split():
            usuarios = usuarios.filter(
                Q(username__icontains=termino) |
                Q(first_name__icontains=termino) |
                Q(last_name__icontains=termino) |
                Q(cedula__icontains=termino) |
                Q(email__icontains=termino) |
                Q(rol__nombre_rol__icontains=termino)
            )

    paginator = Paginator(usuarios, 10)
    page_number = request.GET.get('page')
    usuarios = paginator.get_page(page_number)

    return render(request, 'usuarios/lista_usuarios.html', {
        'usuarios': usuarios,
        'buscar': buscar,
        'page_obj': usuarios
    })
@login_required
@rol_requerido(['Administrador'])
def crear_usuario(request):

    if request.method == 'POST':

        form = UsuarioForm(request.POST)

        if form.is_valid():

            usuario = form.save(commit=False)
            usuario.is_active = usuario.estado

            password = form.cleaned_data['password']
            usuario.set_password(password)
            usuario.save()

            Auditoria.objects.create(
                usuario=request.user,
                accion='CREACIÓN DE USUARIO',
                descripcion=(
                    f'El administrador {request.user.username} creó el usuario '
                    f'{usuario.username} con rol {usuario.rol.nombre_rol}.'
                )
            )

            messages.success(
                request,
                'Usuario creado correctamente.'
            )

            return redirect('usuarios')

        else:

            messages.error(
                request,
                'No se pudo crear el usuario. Revisa los datos.'
            )

    else:

        form = UsuarioForm()

    return render(request, 'usuarios/crear_usuario.html', {
        'form': form
    })
@login_required
@rol_requerido(['Administrador'])
@transaction.atomic
def editar_usuario(request, id):

    usuario = get_object_or_404(Usuario, pk=id)

    if request.method == 'POST':

        rol_anterior = usuario.rol.nombre_rol if usuario.rol else 'Sin rol'
        estado_anterior = 'Activo' if usuario.estado else 'Inactivo'
        activo_django_anterior = usuario.is_active
        correo_anterior = usuario.email
        telefono_anterior = usuario.telefono

        form = UsuarioEditarForm(request.POST, instance=usuario)

        if form.is_valid():

            usuario_editado = form.save(commit=False)

            nueva_password = form.cleaned_data.get('nueva_password')

            password_actualizada = False

            if nueva_password:
                usuario_editado.set_password(nueva_password)
                password_actualizada = True

            # No reactivar una cuenta bloqueada por Django al editar otros datos.
            if not usuario_editado.estado:
                usuario_editado.is_active = False
            elif estado_anterior == 'Inactivo':
                usuario_editado.is_active = True
            usuario_editado.save()

            rol_nuevo = usuario_editado.rol.nombre_rol if usuario_editado.rol else 'Sin rol'
            estado_nuevo = 'Activo' if usuario_editado.estado else 'Inactivo'

            cambios = []
            if activo_django_anterior != usuario_editado.is_active:
                cambios.append(f'Activación Django: {activo_django_anterior} → {usuario_editado.is_active}')

            if correo_anterior != usuario_editado.email:
                cambios.append(
                    f'correo: {correo_anterior} → {usuario_editado.email}'
                )

            if telefono_anterior != usuario_editado.telefono:
                cambios.append(
                    f'teléfono: {telefono_anterior} → {usuario_editado.telefono}'
                )

            if rol_anterior != rol_nuevo:
                cambios.append(
                    f'rol: {rol_anterior} → {rol_nuevo}'
                )

            if estado_anterior != estado_nuevo:
                cambios.append(
                    f'estado: {estado_anterior} → {estado_nuevo}'
                )

            if password_actualizada:
                cambios.append(
                    'contraseña actualizada por el administrador'
                )

            if cambios:
                descripcion_cambios = '; '.join(cambios)
            else:
                descripcion_cambios = 'No se detectaron cambios en los datos permitidos.'

            Auditoria.objects.create(
                usuario=request.user,
                accion='EDICIÓN DE USUARIO',
                descripcion=(
                    f'El administrador {request.user.username} modificó el usuario '
                    f'{usuario_editado.username}. Cambios: {descripcion_cambios}.'
                )
            )

            if password_actualizada:
                Auditoria.objects.create(
                    usuario=request.user,
                    accion='REINICIO DE CONTRASEÑA',
                    descripcion=(
                        f'El administrador {request.user.username} actualizó '
                        f'la contraseña del usuario {usuario_editado.username}.'
                    )
                )

            messages.success(
                request,
                'Usuario actualizado correctamente.'
            )

            return redirect('usuarios')

        else:

            messages.error(
                request,
                'No se pudo actualizar el usuario. Revisa los datos.'
            )

    else:

        form = UsuarioEditarForm(instance=usuario)

    return render(request, 'usuarios/editar_usuario.html', {
        'form': form,
        'usuario': usuario
    })
@login_required
def mi_perfil(request):

    usuario = request.user

    username_anterior = usuario.username
    correo_anterior = usuario.email
    telefono_anterior = usuario.telefono

    if request.method == 'POST':

        form = PerfilUsuarioForm(request.POST, instance=usuario)

        if form.is_valid():

            usuario_editado = form.save(commit=False)

            nueva_password = form.cleaned_data.get('nueva_password')

            password_actualizada = False

            if nueva_password:
                usuario_editado.set_password(nueva_password)
                password_actualizada = True

            usuario_editado.save()

            if password_actualizada:
                update_session_auth_hash(request, usuario_editado)

            cambios = []

            if username_anterior != usuario_editado.username:
                cambios.append(
                    f'usuario: {username_anterior} → {usuario_editado.username}'
                )

            if correo_anterior != usuario_editado.email:
                cambios.append(
                    f'correo: {correo_anterior} → {usuario_editado.email}'
                )

            if telefono_anterior != usuario_editado.telefono:
                cambios.append(
                    f'teléfono: {telefono_anterior} → {usuario_editado.telefono}'
                )

            if password_actualizada:
                cambios.append(
                    'contraseña actualizada'
                )

            if cambios:
                descripcion_cambios = '; '.join(cambios)
            else:
                descripcion_cambios = 'No se detectaron cambios.'

            Auditoria.objects.create(
                usuario=request.user,
                accion='ACTUALIZACIÓN DE PERFIL',
                descripcion=(
                    f'El usuario {username_anterior} actualizó su perfil. '
                    f'Cambios: {descripcion_cambios}.'
                )
            )

            if password_actualizada:
                Auditoria.objects.create(
                    usuario=request.user,
                    accion='CAMBIO DE CONTRASEÑA',
                    descripcion=(
                        f'El usuario {username_anterior} cambió su propia contraseña.'
                    )
                )

            messages.success(
                request,
                'Perfil actualizado correctamente.'
            )

            return redirect('mi_perfil')

        else:

            messages.error(
                request,
                'No se pudo actualizar el perfil. Revisa los datos.'
            )

    else:

        form = PerfilUsuarioForm(instance=usuario)

    return render(request, 'usuarios/mi_perfil.html', {
        'form': form,
        'usuario': usuario
    })


@login_required
@rol_requerido(['Administrador'])
def eliminar_usuario(request, id):
    from django.db import transaction
    from django.http import HttpResponseNotAllowed
    from django.shortcuts import get_object_or_404

    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    with transaction.atomic():
        usuario = get_object_or_404(Usuario.objects.select_for_update(), pk=id)
        if (usuario.pk == request.user.pk or usuario.is_superuser
                or getattr(usuario.rol, 'nombre_rol', None) == 'Administrador'):
            messages.error(request, 'Esta cuenta administrativa no se puede desactivar desde esta acción.')
            return redirect('usuarios')
        if not usuario.estado and not usuario.is_active:
            messages.info(request, 'El usuario ya está desactivado.')
            return redirect('usuarios')
        usuario.estado = False
        usuario.is_active = False
        usuario.save(update_fields=['estado', 'is_active'])
        Auditoria.objects.create(
            usuario=request.user,
            accion='DESACTIVACIÓN DE USUARIO',
            descripcion=f'Se desactivó el usuario {usuario.username} (ID {usuario.pk}). Se conserva su historial.',
        )
    messages.success(request, 'Usuario desactivado. Su historial se conserva.')
    return redirect('usuarios')
@login_required
@rol_requerido(['Administrador'])
def lista_roles(request):
    roles = Rol.objects.all().order_by('nombre_rol')

    paginator = Paginator(roles, 10)
    page_number = request.GET.get('page')
    roles = paginator.get_page(page_number)

    return render(request, 'usuarios/lista_roles.html', {
        'roles': roles,
        'page_obj': roles
    })

@login_required
@rol_requerido(['Administrador'])
def crear_rol(request):

    if request.method == 'POST':

        form = RolForm(request.POST)

        if form.is_valid():

            form.save()

            messages.success(request, 'Rol creado correctamente.')

            return redirect('roles')

        else:

            messages.error(request, 'No se pudo crear el rol.')

    else:

        form = RolForm()

    return render(request, 'usuarios/crear_rol.html', {
        'form': form
    })


@login_required
@rol_requerido(['Administrador'])
def editar_rol(request, id):

    rol = Rol.objects.get(id=id)

    if request.method == 'POST':

        form = RolForm(request.POST, instance=rol)

        if form.is_valid():

            form.save()

            messages.success(request, 'Rol actualizado correctamente.')

            return redirect('roles')

        else:

            messages.error(request, 'No se pudo actualizar el rol.')

    else:

        form = RolForm(instance=rol)

    return render(request, 'usuarios/editar_rol.html', {
        'form': form,
        'rol': rol
    })

@login_required
@rol_requerido(['Administrador'])
def eliminar_rol(request, id):

    rol = Rol.objects.get(id=id)

    rol.delete()

    messages.success(request, 'Rol eliminado correctamente.')

    return redirect('roles')

@login_required
def marcar_notificaciones_leidas(request):
    Notificacion.objects.filter(
        usuario=request.user,
        estado=False
    ).update(estado=True)

    return redirect('dashboard')

@login_required
def marcar_notificacion_leida(request, id):
    notificacion = Notificacion.objects.get(
        id=id,
        usuario=request.user
    )

    notificacion.estado = True
    notificacion.save()

    return redirect('dashboard')




@login_required
@rol_requerido(['Administrador'])
def restablecer_password_usuario(request, id):

    usuario = Usuario.objects.get(id=id)

    if request.method == 'POST':

        form = CambiarPasswordForm(request.POST)

        if form.is_valid():

            nueva_password = form.cleaned_data['password']

            usuario.set_password(nueva_password)
            usuario.save()

            Auditoria.objects.create(
                usuario=request.user,
                accion='REINICIO DE CONTRASEÑA',
                descripcion=(
                    f'El administrador {request.user.username} '
                    f'restableció la contraseña del usuario '
                    f'{usuario.username}.'
                )
            )

            messages.success(
                request,
                'Contraseña restablecida correctamente.'
            )

            return redirect('usuarios')

        else:

            messages.error(
                request,
                'No se pudo restablecer la contraseña.'
            )

    else:

        form = CambiarPasswordForm()

    return render(
        request,
        'usuarios/restablecer_password.html',
        {
            'form': form,
            'usuario': usuario
        }
    )