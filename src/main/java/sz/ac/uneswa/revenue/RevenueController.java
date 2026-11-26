package sz.ac.uneswa.revenue;
import org.springframework.http.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.transaction.annotation.Transactional;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.*;
@RestController @RequestMapping("/api") public class RevenueController {
 private final PaymentRepository payments;private final AuditRepository audits;
 private static final Map<String,BigDecimal> FEES=Map.of("Birth Certificate",new BigDecimal("50.00"),"Business Licence",new BigDecimal("250.00"),"Permit Application",new BigDecimal("120.00"));
 public RevenueController(PaymentRepository p,AuditRepository a){payments=p;audits=a;}
 public record NewRequest(String citizenName,String service){}
 public record PayRequest(BigDecimal amount){}
 @GetMapping("/government/services") public Map<String,BigDecimal> services(){return FEES;}
 @PostMapping("/government/requests") @ResponseStatus(HttpStatus.CREATED) @Transactional
 public PaymentRequest create(@RequestBody NewRequest input){
  if(input==null||input.citizenName()==null||input.citizenName().isBlank()||input.citizenName().length()>120||!FEES.containsKey(input.service()))throw new ResponseStatusException(HttpStatus.BAD_REQUEST,"Valid citizen name and listed service required");
  String ref="GOV-"+UUID.randomUUID().toString().substring(0,8).toUpperCase();
  PaymentRequest x=payments.save(new PaymentRequest(ref,input.citizenName().trim(),input.service(),FEES.get(input.service())));
  audits.save(new AuditEvent(ref,"GOVERNMENT","REQUEST_CREATED"));return x;
 }
 @GetMapping("/government/requests") public List<PaymentRequest> all(){return payments.findAll();}
 @GetMapping("/government/requests/{reference}") public PaymentRequest get(@PathVariable String reference){return find(reference);}
 @PostMapping("/eptc/payments/{reference}") @Transactional public PaymentRequest pay(@PathVariable String reference,@RequestBody PayRequest input){
  PaymentRequest x=find(reference);
  if(!"PENDING".equals(x.status))throw new ResponseStatusException(HttpStatus.CONFLICT,"Payment already recorded");
  if(input==null||input.amount()==null||input.amount().compareTo(x.amount)!=0)throw new ResponseStatusException(HttpStatus.BAD_REQUEST,"Exact fee required");
  x.status="PAID";x.paidAt=Instant.now();x.receiptNumber="EPTC-"+UUID.randomUUID().toString().substring(0,8).toUpperCase();
  audits.save(new AuditEvent(reference,"EPTC","PAYMENT_RECORDED"));return payments.save(x);
 }
 @PostMapping("/ers/reconcile/{reference}") @Transactional public PaymentRequest reconcile(@PathVariable String reference){
  PaymentRequest x=find(reference);
  if(!"PAID".equals(x.status))throw new ResponseStatusException(HttpStatus.CONFLICT,"Only paid requests can be reconciled");
  x.status="RECONCILED";x.reconciledAt=Instant.now();audits.save(new AuditEvent(reference,"ERS","PAYMENT_RECONCILED"));return payments.save(x);
 }
 @GetMapping("/audit/{reference}") public List<AuditEvent> audit(@PathVariable String reference){find(reference);return audits.findByReferenceOrderByCreatedAtAsc(reference);}
 private PaymentRequest find(String reference){return payments.findByReference(reference).orElseThrow(()->new ResponseStatusException(HttpStatus.NOT_FOUND,"Unknown reference"));}
}
