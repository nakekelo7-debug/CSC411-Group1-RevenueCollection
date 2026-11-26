package sz.ac.uneswa.revenue;
import org.springframework.data.jpa.repository.JpaRepository;
import java.util.Optional;
public interface PaymentRepository extends JpaRepository<PaymentRequest,Long>{Optional<PaymentRequest> findByReference(String reference);}
