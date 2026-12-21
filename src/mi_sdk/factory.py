"""Service factory for dependency injection"""

from .cache.helper import ResponseCache
from .config.settings import SDKSettings
from .config.stop_loss_settings import StopLossSettings
from .domain.exceptions import ConfigurationError
from .interfaces.sector_performance_service import SectorPerformanceService
from .providers.common.exceptions import ProviderError
from .providers.fmp.fmp_adapter import FMPAdapter
from .providers.fmp.fmp_analyst import FMPAnalystAdapter
from .providers.fmp.fmp_company import FMPCompanyAdapter
from .providers.fmp.fmp_earnings import FMPEarningsAdapter
from .providers.fmp.fmp_technical import FMPTechnicalAdapter
from .services.analyst_service import AnalystService
from .services.batch_result_handler import translate_provider_error
from .services.calculation_service import CalculationService
from .services.company_service import CompanyService
from .services.earnings_service import EarningsService
from .services.exceptions import MarketDataError
from .services.sector_leadership_service import SectorLeadershipService
from .services.sector_performance_service import SectorPerformanceServiceImpl
from .services.sector_summary_service import SectorSummaryService
from .services.technical_service import TechnicalService


class ServiceFactory:
    """Factory for creating services with proper dependencies"""

    def __init__(self, settings: SDKSettings, response_cache: ResponseCache | None = None) -> None:
        self.settings = settings
        self.response_cache = response_cache

    def create_sector_performance_service(self) -> SectorPerformanceService:
        """Create sector performance service with configured adapter"""

        adapter = self._build_adapter()
        return SectorPerformanceServiceImpl(adapter)

    def create_sector_summary_service(self) -> SectorSummaryService:
        """Create sector summary service with configured adapter."""

        adapter = self._build_adapter()
        return SectorSummaryService(adapter=adapter, cache=self.response_cache)

    def create_sector_leadership_service(self) -> SectorLeadershipService:
        """Create leadership service using the configured sector summary service."""
        return SectorLeadershipService(self.create_sector_summary_service())

    def create_analyst_service(self) -> AnalystService:
        """Create the analyst service with the configured provider and timeout."""
        if self.settings.provider.lower() != "fmp":
            raise ConfigurationError("Unsupported analyst provider.")
        api_key = self.settings.providers.fmp_api_key
        if not api_key or not api_key.strip():
            raise ConfigurationError("Analyst provider credentials are not configured.")
        return AnalystService(
            FMPAnalystAdapter(api_key=api_key, timeout=self.settings.providers.request_timeout),
            cache=self.response_cache,
        )

    def create_company_service(self) -> CompanyService:
        """Create a company service using configured credentials and request timeout."""
        if self.settings.provider.lower() != "fmp":
            raise MarketDataError(
                "Unsupported company provider.",
                "CONFIGURATION_ERROR",
                retryable=False,
            )
        try:
            adapter = FMPCompanyAdapter(
                api_key=self.settings.providers.fmp_api_key or "",
                timeout=self.settings.providers.request_timeout,
            )
        except ProviderError as exc:
            raise translate_provider_error(exc) from exc
        return CompanyService(adapter, cache=self.response_cache)

    def create_earnings_service(self) -> EarningsService:
        """Create the earnings service using configured credentials and request timeout."""
        if self.settings.provider.lower() != "fmp":
            raise MarketDataError(
                "Unsupported earnings provider.",
                "CONFIGURATION_ERROR",
                retryable=False,
            )
        try:
            adapter = FMPEarningsAdapter(
                api_key=self.settings.providers.fmp_api_key or "",
                timeout=self.settings.providers.request_timeout,
            )
        except ProviderError as exc:
            raise translate_provider_error(exc) from exc
        return EarningsService(adapter, cache=self.response_cache)

    def create_technical_service(self) -> TechnicalService:
        """Create the technical service using configured credentials and request timeout."""
        if self.settings.provider.lower() != "fmp":
            raise MarketDataError(
                "Unsupported technical provider.",
                "CONFIGURATION_ERROR",
                retryable=False,
            )
        try:
            adapter = FMPTechnicalAdapter(
                api_key=self.settings.providers.fmp_api_key or "",
                timeout=self.settings.providers.request_timeout,
            )
        except ProviderError as exc:
            raise translate_provider_error(exc) from exc
        return TechnicalService(adapter, cache=self.response_cache)

    def create_calculation_service(
        self,
        settings: StopLossSettings | None = None,
    ) -> CalculationService:
        """Create stop-loss and risk-reward calculations backed by the company and analyst SDKs."""
        return CalculationService(
            self.create_company_service(),
            settings,
            cache=self.response_cache,
            analyst_service=self.create_analyst_service(),
        )

    def _build_adapter(self) -> FMPAdapter:
        if self.settings.provider.lower() == "fmp":
            if not self.settings.providers.fmp_api_key:
                raise ValueError("FMP API key not configured")

            return FMPAdapter(
                api_key=self.settings.providers.fmp_api_key,
                timeout=self.settings.providers.request_timeout,
            )

        raise ValueError(f"Unsupported provider: {self.settings.provider}")
