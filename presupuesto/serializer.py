from rest_framework import serializers

from .models import Presupuesto
from .services import (
    ReglaPresupuestoError,
    validar_categoria_egreso,
    validar_fecha_fin_no_pasada,
    validar_limite,
    validar_presupuesto,
)


class PresupuestoSerializer(serializers.ModelSerializer):
    """Serializer de Presupuesto. Expone el nombre de la categoría como solo lectura."""
    categoria_nombre = serializers.CharField(source='categoria.nombre', read_only=True)
    categoria_icono = serializers.CharField(source='categoria.icono', read_only=True)

    class Meta:
        model = Presupuesto
        fields = '__all__'
        read_only_fields = ('fecha_creacion', 'usuario')

    def create(self, validated_data):
        validated_data['usuario'] = self.context['request'].user
        return super().create(validated_data)

    def validate_limite(self, value):
        try:
            validar_limite(value)
        except ReglaPresupuestoError as exc:
            raise serializers.ValidationError(str(exc))
        return value

    def validate_categoria(self, value):
        try:
            validar_categoria_egreso(value)
        except ReglaPresupuestoError as exc:
            raise serializers.ValidationError(str(exc))
        return value

    def validate_fecha_fin(self, value):
        """La fecha fin no puede quedar en el pasado.

        Al editar solo se valida si la fecha cambia, para poder ajustar el
        límite de un presupuesto que termina hoy o que ya cerró.
        """
        original = self.instance.fecha_fin if self.instance else None
        try:
            validar_fecha_fin_no_pasada(value, original)
        except ReglaPresupuestoError as exc:
            raise serializers.ValidationError(str(exc))
        return value

    def validate(self, data):
        usuario = self.context['request'].user
        instancia = self.instance
        categoria = data.get('categoria') or (instancia.categoria if instancia else None)
        limite = data.get('limite') if 'limite' in data else (instancia.limite if instancia else None)
        is_activo = data.get('is_activo', instancia.is_activo if instancia else None)
        fecha_inicio = data.get('fecha_inicio') or (instancia.fecha_inicio if instancia else None)
        fecha_fin = data.get('fecha_fin') or (instancia.fecha_fin if instancia else None)

        try:
            validar_presupuesto(
                usuario, categoria, limite, fecha_inicio, fecha_fin,
                is_activo=is_activo,
                excluir_id=instancia.id if instancia else None,
                fecha_fin_original=instancia.fecha_fin if instancia else None,
            )
        except ReglaPresupuestoError as exc:
            raise serializers.ValidationError(str(exc))
        return data
