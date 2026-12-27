# BT yönetimi: araçlar, kontrol listeleri ve çalışma notları

BT yöneticileri için kurtarma testi, denetim, bütçe, tedarikçi ve geçiş çalışmaları. Araçların ve belgelerin dili İngilizcedir; bu sayfa nerede ne bulacağınızı gösterir. İngilizce ana sayfa: [README.md](README.md).

## Kendi verinizle çalıştırabileceğiniz araçlar

| İhtiyaç | Araç |
|---|---|
| **Taşıma** | [Geçiş penceresi planlayıcısı](kits/microsoft-365-weekend-migration/README.md#plan-the-window-in-one-command): posta ve dosya geçişi hafta sonuna sığar mı?<br>[Dosya paylaşımı ön kontrolü](kits/microsoft-365-weekend-migration/file-share-check.md): paylaşım SharePoint'e taşınmadan önce neler sorun çıkarır?<br>[Dosya kopyası kontrolü](kits/file-server-migration/README.md): robocopy her şeyi kopyaladı mı? |
| **Kurtarma** | [Kurtarma testi araçları](kits/disaster-recovery-test/README.md): sunucular hangi sırayla açılmalı, test hedefleri tutturdu mu? |
| **Günlük işletim** | [Günlük işletim kontrolü](kits/daily-operations-check/README.md): hangi rapor e-postası gelmedi, ne tekrarlıyor, neyin süresi veya yeri doluyor?<br>[Yama kanıtı](kits/patch-evidence/README.md): hangi Windows, Debian ve Ubuntu sunucuları geride, hangileri rapor göndermedi?<br>[Destek ekibinin haftası](kits/support-team-week/README.md): iş, o hafta çalışan kişilere sığıyor mu? |
| **Karar** | [Bütçe ve sözleşmeler](kits/budget-and-contracts/README.md): her sözleşme için ne zaman karar verilmeli: devam, küçültme veya değiştirme?<br>[BT ayrılması](kits/it-separation/README.md): her hizmet ne zaman ayrılabilir, gecikme kaça mal olur? |

Her aracın neye ihtiyaç duyduğu kendi sayfasındadır. Örnek veriler kurgusaldır.

## Dört alan

### Kurtarma

- [Tam kapsamlı kurtarma testi](case-studies/01-disaster-recovery-test.md): yöntem ve kontrol listesi
- Doldurulacak [test planı](templates/disaster-recovery-test-plan.md) ve [tek sayfalık test raporu](templates/disaster-recovery-test-report.md)
- [Planlı kapatma ve açma](playbooks/planned-shutdown-and-startup.md)
- [Büyük olay müdahale planı](templates/major-incident-runbook.md) ve [olay sonrası değerlendirme](templates/post-incident-review.md)

### Denetim

- [BT denetimine yanıt verme](case-studies/04-responding-to-an-it-audit.md): sorumlusu ve tarihi belli tek bir takip planı
- [Denetime hazırlık](playbooks/audit-readiness.md): hangi kanıtın hazır tutulacağı
- [Dosya erişim yetkilerinin veri sahibince gözden geçirilmesi](playbooks/file-access-review-by-owner.md)
- [BT süreçleri için iç denetim kontrol listesi](playbooks/it-process-internal-audit-checklist.md)

### Bütçe ve tedarikçiler

- [Yönetilen hizmet faturasını inceleme](case-studies/05-reviewing-a-managed-services-model.md): birimler, sorumlular ve çıkış maliyeti
- [BT bütçe modeli](playbooks/it-budget-model.md) ve [bütçe tablosu](templates/it-budget-template.csv)
- [Tedarikçi yönetimi](playbooks/vendor-management.md) ve [sözleşme inceleme listesi](templates/vendor-review-checklist.md)

### Geçiş ve ayrılma

- [Microsoft 365 hafta sonu geçiş kiti](kits/microsoft-365-weekend-migration/README.md) ve [böyle bir hafta sonundan öğrendiklerim](case-studies/09-weekend-mail-and-file-migration.md)
- [Geçişi iş birimlerinin kesintiye dayanma süresine göre planlama](playbooks/project-migration-method.md)
- [Dosya sunucusu ve DFS geçişi](playbooks/file-server-and-dfs-migration.md)
- [Satılan bir işletmenin BT altyapısını ayırma](playbooks/it-separation-for-a-divested-asset.md)

## Bu sayfalar hakkında

Ben Umut Becan, BT yöneticisiyim; 2010'dan beri tam zamanlı olarak BT alanında çalışıyorum. Belgeler kısadır: amaç, yöntem ve sonucun nasıl kontrol edileceği. Hepsi bu depo için yeniden ve genelleştirilerek yazıldı. Hiçbir işveren, müşteri veya tedarikçi anlatılmıyor. Örneklerdeki rakamlar temsilîdir; ölçülmüş rakam veren not bunu kendisi belirtir. Bunun nasıl kontrol edildiği: [REDACTION.md](REDACTION.md).

Sorularınız ve iş teklifleri için: [LinkedIn](https://www.linkedin.com/in/umutbecan).

---

## Diğer belgeler

- **Yöntem notları:** [BT karnesi](case-studies/02-it-kpi-scorecard.md), [ofis ağının yenilenmesi](case-studies/03-office-network-renewal.md), [güvenlik farkındalığı programı](case-studies/06-security-awareness-program-design.md), [log saklama ve misafir Wi-Fi tasarımı](case-studies/07-compliance-logging-and-guest-wifi-design.md), [lokasyonları karşılaştırma](case-studies/08-comparing-sites-to-set-an-infrastructure-baseline.md)
- **Günlük işletim:** [servis masası](playbooks/itsm-and-service-desk.md), [günlük kontrol listesi](playbooks/daily-operations-checklist.md), [kullanıcı cihazları](playbooks/endpoint-operations.md), [KPI kataloğu](playbooks/it-kpi-catalog.md)
- **Güvenlik:** [yama yönetimi](playbooks/patch-management.md), [zafiyet yönetimi](playbooks/vulnerability-management-and-testing.md), [sıkılaştırma](playbooks/security-hardening-baseline.md)
- **Proje ve geçiş:** [altyapı projesi iş planı](playbooks/infrastructure-project-workplan.md), [çok lokasyonlu standartlaştırma](playbooks/multi-site-standardization.md), [e-posta geçişi](playbooks/mail-and-collaboration-migration.md), [santral geçişi](playbooks/telephony-cutover.md), [20 tür geçiş projesi](playbooks/migration-project-catalog.md)
- **Şablonların tam listesi:** [templates](templates/README.md)

### Diğer

- [Bir veritabanı düzeltmesinin uygulama sonrası incelemesi](case-studies/10-post-implementation-review-after-a-data-read-fix.md)
- [Geçişlerde otomasyon ve yapay zekâ](playbooks/migration-automation-and-llm-operations.md), [halka açık şirketlerde kapalı ortam yapay zekâ](playbooks/private-ai-and-data-security-for-listed-companies.md), [çerçevelerle karşılaştırma](playbooks/migration-frameworks-and-perspectives.md)
- [Akademik](academic/README.md): üniversite ders projeleri

### İlgili depolar

- [enterprise-infrastructure-lab](https://github.com/UmutBecan/enterprise-infrastructure-lab): küçük bir sanallaştırma laboratuvarından notlar; [dolu disk yüzünden başarısız olan yedek](https://github.com/UmutBecan/enterprise-infrastructure-lab/blob/main/docs/backup-capacity-incident.md) dahil
- [security-operations-toolkit](https://github.com/UmutBecan/security-operations-toolkit): bir alan adının e-posta, TLS, web ve DNS ayarlarını salt okunur denetler

## Lisans

Belgeler: [CC BY 4.0](LICENSE). **Kaynak göstermek zorunludur**; kullanılacak ifade [ATTRIBUTION.md](ATTRIBUTION.md) dosyasındadır.
Yazılım (`scripts/`, `tests/`, `kits/` içindeki betikler (`tools/`, `build/`, `demo/` ve `tests/` klasörleri), `academic/computer-service-records/`): [MIT](LICENSE-CODE).
