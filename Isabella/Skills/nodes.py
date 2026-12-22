"""User-controlled device trust Skills."""

from .base import ParameterSpec, RiskLevel, SkillDefinition, SkillResult


def create_node_security_skills(nodes, devices):
    def start(_):
        data = devices.start_pairing()
        return SkillResult(True, "nodes.start_pairing", "Janela de pareamento aberta por tempo limitado.", data)

    def list_trusted(_):
        items = [{"node_id": item.node_id, "permissions": list(item.permissions), "created_at": item.created_at}
                 for item in devices.store.list() if item.trust_status.value == "TRUSTED"]
        return SkillResult(True, "nodes.list_trusted", f"{len(items)} dispositivo(s) confiável(is).", {"devices": items})

    def revoke(args):
        nodes.revoke(args["node_id"])
        return SkillResult(True, "nodes.revoke", "Dispositivo revogado.", {"node_id": args["node_id"]})

    def approve(args):
        if not devices.verify_code(args["pairing_id"], args["code"]):
            return SkillResult(False, "nodes.approve_pairing", "Código inválido, expirado ou já utilizado.", error_code="PAIRING_CODE_INVALID", status="rejected")
        permissions = None
        if args.get("allow_critical", False):
            permissions = tuple(devices.config["default_permissions"]) + ("confirm_critical",)
        record = devices.approve(args["pairing_id"], permissions)
        node = nodes.get(record.node_id)
        if node:
            nodes.trust(record.node_id)
        return SkillResult(True, "nodes.approve_pairing", "Dispositivo aprovado. Ele já pode reconectar com sua credencial.", {"node_id": record.node_id})

    return [
        SkillDefinition("nodes.start_pairing", "Parear dispositivo", "Abre uma janela temporária de pareamento.", "nodes", {}, RiskLevel.CAUTION, start),
        SkillDefinition("nodes.list_trusted", "Dispositivos confiáveis", "Lista dispositivos aprovados.", "nodes", {}, RiskLevel.SAFE, list_trusted),
        SkillDefinition("nodes.approve_pairing", "Aprovar pareamento", "Confirma o código exibido nos dois dispositivos.", "nodes", {"pairing_id": ParameterSpec(str), "code": ParameterSpec(str), "allow_critical": ParameterSpec(bool, required=False)}, RiskLevel.CAUTION, approve),
        SkillDefinition("nodes.revoke", "Revogar dispositivo", "Revoga permanentemente a credencial atual.", "nodes", {"node_id": ParameterSpec(str)}, RiskLevel.CRITICAL, revoke),
    ]
