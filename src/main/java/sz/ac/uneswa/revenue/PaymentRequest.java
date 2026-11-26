package sz.ac.uneswa.revenue;
import jakarta.persistence.*;
import java.math.BigDecimal;
import java.time.Instant;
@Entity public class PaymentRequest {
 @Id @GeneratedValue(strategy=GenerationType.IDENTITY) public Long id;
 @Column(unique=true,nullable=false) public String reference;
 public String citizenName;
 public String service;
 @Column(precision=14,scale=2) public BigDecimal amount;
 public String status="PENDING";
 public Instant createdAt=Instant.now();
 public Instant paidAt;
 public Instant reconciledAt;
 public String receiptNumber;
 protected PaymentRequest(){}
 public PaymentRequest(String reference,String citizenName,String service,BigDecimal amount){this.reference=reference;this.citizenName=citizenName;this.service=service;this.amount=amount;}
}
