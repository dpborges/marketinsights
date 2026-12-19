Create or Modify a service 

**Context**

- fmp providers:  	/src/mi_sdk/providers/fmp
- Exceptions:		.github/prompts/exception_management/exception_management.md
- Sdk services:		/src/mi_sdk/services
- API router		/src/mi_api/routers

Use the .claude/rules/market-data.md rules for formatting data values.

Read the .github/prompt_templates/pre-execution-basic-review.md before proceeding with rest of this prompt.

## Provider layer
>>Instruction: select the provider goal to achieve
- Goal: create new  FMP domain specific adapter  and create new method in new adapter
- Goal: add new method to existing FMP domain specific adapter

>>Instruction: enter domain name and method name
- Domain name:  enter-domain-name-here
- Method name:  enter-method-name-here

>>Instruction: enter FMP url to be used by the aforementioned method.
Use following FMP URL when method is called: 

https://financialmodelingprep.com/stable/income-statement-growth?symbol=<Symbol>&period=quarter&limit=QUARTERS&apikey=<API-KEY> 

>>Instruction: specify parameters and any default values
- Parameters available on method: period, limit
- Provide default values for given parameter:  period=quarter, limit=8

When creating a  new FMP provider domain,  create a new file in the ‘fmp providers’ folder listed in the context section.  Use filename format fmp_<domain-name>.py.

If you add a method to an existing FMP provider domain,  look up file  fmp_<domain-name>.py ‘fmp providers’ folder listed in the context section, where <domain-name> is the domain name.

## SDK layer
>>Instruction: select option 1 or 2 
- Goal: create new  SDK service and create new method in the SDK service
- Goal: add new method to existing SDK service

**Instructions for method 1**
>>Instruction: enter service name and method name
- Service name:  enter-service-name-here  (eg. company, earnings)
- Method name:  enter-method-name-here  (eg. get_company_profile)

>>Instruction: specify parameters and any default values
- Parameters available on method: symbols, others…..
- Provide default values for given parameter:  

Allow the symbols parameter to accept from 1 to 10 symbols per request. Underneath the covers, the SDK will call the provider up to 10 times in parallel.

>>Instruction: specify which optional implementation options you would like and delete ones you do not need

**Implement field query parameters** 
The provider is returning a large set of fields in the JSON response. I would like to designate a set of fields as anchor fields, which would always appear in the response and  I would like to add a fields parameter to designate which fields I would like to appear in response. The fields parameter can accept a named set of fields from the payload. Below is an example of anchor fields and field groups.

```json
ANCHOR_FIELDS = [
    "symbol",
    "date",
    "fiscalYear",
    "period",
    "reportedCurrency",
]

FIELD_GROUPS = {
    "headline": [
        "growthRevenue",
        "growthGrossProfit"
    ],
    "margins_and_costs": [
        "growthGrossProfitRatio",
        "growthCostOfRevenue"
    ],
    "opex_drivers": [
        "growthResearchAndDevelopmentExpenses",
        "growthSellingAndMarketingExpenses",
        "growthGeneralAndAdministrativeExpenses"
    ],
    "profitability_and_tax": [
        "growthEBIT",
        "growthEBITDA",
        "growthOperatingIncome"
    ],
    "per_share_and_dilution": [
        "growthEPS",
        "growthEPSDiluted",
    ],
    "non_operating_and_adjustments": [
        "growthInterestIncome",
        "growthInterestExpense",
        "growthNetInterestIncome",
    ],
}
```

**Business Rules**
>> Instruction: provide description of business logic to implement in the SDK layer for this method

Describe business logic here for method 1

**Instructions for method 2**
>>Instruction: enter service name and method name
- Service name:  enter-service-name-here  (eg. company, earnings)
- Method name:  enter-method-name-here  (eg. get_company_profile)

>>Instruction: specify parameters and any default values
- Parameters available on method: symbols, others…..
- Provide default values for given parameter:  

Allow the symbols parameter to accept from 1 to 10 symbols per request. Underneath the covers, the SDK will call the provider up to 10 times in parallel.

**Implement field query parameters**
The provider is returning a large set of fields in the JSON response. I would like to designate a set of fields as anchor fields, which would always appear in the response and  I would like to add a fields parameter to designate which fields I would like to appear in response. The fields parameter can accept a named set of fields from the payload. The anchor fields and fieldnames that can be provided as values are listed below. For example, fields=headline  or fields=margins_and_costs. If fields=all, returns all the fields are shown under the defined field group.  

**Business Rules**
Instruction: provide description of business logic to implement in the SDK layer for this method
This is the business logic to apply for this method


## API Layer
>>Instruction: provider router name
- Router name: earnings

>>Instruction: specify whether creating new router or updating existing router
- Create an API router in the folder API router folder in the context 
- Update  API router in the folder API router folder in the context 

>>Instruction: provide sample urls to be supported
Supported sample URLs
- /earnings/quarterly?symbols=IBM,ORCL&limit=4
- /earnings/yoy_growth_score?symbols=IBM,ORCL

>>Instruction: provide instructions on rules for processing endpoint
- For sample route 1, default SDK period to quarter, like so, period=quarter
- For sample route 2, default limit to 8, default field value field=yoy-growth-field, which would also return anchor fields.
