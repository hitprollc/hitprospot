"""Configuration HitProSpot, lue depuis les variables d'environnement (.env)."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="HPS_", extra="ignore")

    app_name: str = "HitProSpot"
    env: str = "production"  # production | development | test
    secret_key: str = "change-me-please-change-me-please-32b"
    database_url: str = "postgresql+psycopg://hitprospot:hitprospot@db:5432/hitprospot"
    public_url: str = "http://localhost:8080"  # URL publique du VPS (https://hotspot.exemple.com)
    # Mode de déploiement (module 9) : cloud = VPS + tunnels WireGuard ; local = mini-PC sur le
    # réseau du MikroTik, sans VPS ni WireGuard
    deploy_mode: str = "cloud"
    local_server_ip: str = ""  # mode local : IP LAN du mini-PC (vue par le MikroTik)
    cors_origins: str = ""  # liste séparée par des virgules, vide = même origine

    access_token_minutes: int = 60 * 12
    # Production : le tableau de bord exige HTTPS. Mettre true uniquement pour une installation
    # locale sur un réseau de confiance sans certificat (voir docs/INSTALLATION.md).
    allow_insecure_http: bool = False
    # Anti force brute : verrouillage d'un compte après N échecs (durée en minutes, doublée à chaque récidive)
    login_max_failures: int = 5
    login_lock_minutes: int = 15

    # Mode démonstration : crée un routeur simulé et des données d'exemple au premier démarrage
    demo_mode: bool = False

    # WireGuard (côté VPS)
    wg_interface: str = "wg0"
    wg_server_public_key: str = ""
    wg_endpoint: str = ""  # IP publique ou nom DNS du VPS
    wg_port: int = 51820
    wg_network: str = "10.66.0.0/24"
    wg_server_ip: str = "10.66.0.1"
    wg_peers_file: str = "/etc/hitprospot/wg/peers.conf"

    # Synchronisation routeurs
    sync_interval_seconds: int = 60
    router_timeout_seconds: float = 10.0

    # Paiements
    moncash_mode: str = "sandbox"  # sandbox | live
    moncash_client_id: str = ""
    moncash_client_secret: str = ""
    natcash_api_url: str = ""
    natcash_api_key: str = ""
    natcash_secret: str = ""
    stripe_secret_key: str = ""
    paypal_mode: str = "sandbox"  # sandbox | live
    paypal_client_id: str = ""
    paypal_client_secret: str = ""
    square_mode: str = "sandbox"  # Cash App Pay via Square : sandbox | live
    square_access_token: str = ""
    square_location_id: str = ""
    zelle_recipient: str = ""  # e-mail ou téléphone Zelle
    zelle_recipient_name: str = ""
    zelle_instructions: str = ""

    # Notifications WhatsApp (API officielle WhatsApp Business Cloud de Meta)
    # Surveillance externe : URL « heartbeat » appelée à chaque cycle du worker
    # (Healthchecks.io, Uptime Kuma « Push », Better Stack…). Sans appel, le service externe alerte.
    heartbeat_url: str = ""
    # Sauvegardes (module 8)
    backup_dir: str = "/var/backups/hitprospot"
    backup_passphrase: str = ""  # phrase secrète de chiffrement des archives (à conserver hors du serveur)
    backup_s3_endpoint: str = ""  # vide = AWS ; sinon Backblaze B2, Wasabi, Scaleway, MinIO...
    backup_s3_region: str = ""
    backup_s3_bucket: str = ""
    backup_s3_prefix: str = "hitprospot/"
    backup_s3_access_key: str = ""
    backup_s3_secret_key: str = ""
    whatsapp_api_version: str = "v25.0"
    whatsapp_phone_number_id: str = ""
    whatsapp_access_token: str = ""
    whatsapp_recipients: str = ""  # numéros au format international, séparés par des virgules
    whatsapp_mode: str = "template"  # template (recommandé) | text (fenêtre de 24 h uniquement)
    whatsapp_template: str = ""  # modèle approuvé avec UN paramètre {{1}} dans le corps
    whatsapp_template_lang: str = "fr"

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    def weak_secret(self) -> bool:
        k = self.secret_key
        return len(k) < 32 or k.startswith("change-me")

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
