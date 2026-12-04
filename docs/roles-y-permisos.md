# Roles y permisos editables (4-dic-2026)

Desde este cambio, ADMIN crea, edita y elimina grupos en **Administración > Grupos**.
Cada grupo tiene casillas ("Qué puede hacer"):

| Casilla | Capacidad en el código | Qué permite |
|---|---|---|
| Solicitar materiales | `SOL_MAT` | Crear, Ampliar a Centro, Modificar, Bloquear/desbloquear materiales |
| Solicitar servicios | `SOL_SER` | Crear y Modificar servicios |
| Validar solicitudes | `VAL_MAT` | Bandeja "Por validar"; lo que crea va directo a DM |
| Terminar partidas (Datos Maestros) | `DM` | Bandeja "Datos Maestros" |
| Ver catálogo de materiales / servicios | `CAT_MAT` / `CAT_SER` | Consulta de cada catálogo |
| Importar catálogo y modificación masiva | `IMPORTAR` | Importar TXT, modificación masiva |
| Administrar WebDM | `ADMIN` | Panel, Respaldos, Petición de borrado |

- El código nunca pregunta por el nombre del grupo: `usuarios/permisos.py::roles_de()` convierte las casillas de TODOS los grupos del usuario en capacidades.
- Los **Centros** siguen siendo por usuario y aplican a todas sus capacidades.
- Un grupo **con usuarios no se elimina**: primero se le quitan.
- El superusuario conserva Administrar, Importar y ambos catálogos aunque no tenga grupos.
- La migración `usuarios/0009` dio a SOL_MAT, VAL_MAT, DM, ADMIN y CONSULTA las casillas equivalentes a lo que hacían.

Consulta útil en psql:

```sql
SELECT g.name AS grupo, p.name AS casilla
FROM auth_group g
JOIN auth_group_permissions gp ON gp.group_id = g.id
JOIN auth_permission p ON p.id = gp.permission_id
ORDER BY g.name, p.name;
```
