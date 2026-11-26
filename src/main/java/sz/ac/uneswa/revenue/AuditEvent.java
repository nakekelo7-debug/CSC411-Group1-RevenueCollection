package sz.ac.uneswa.revenue;
import jakarta.persistence.*;
import java.time.Instant;
@Entity public class AuditEvent {
 @Id @GeneratedValue(strategy=GenerationType.IDENTITY) public Long id;
 public String reference;
 public String organization;
 public String action;
 public Instant createdAt=Instant.now();
 protected AuditEvent(){}
 public AuditEvent(String reference,String organization,String action){this.reference=reference;this.organization=organization;this.action=action;}
}
