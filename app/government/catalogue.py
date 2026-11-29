"""Government service catalogue (seed data).

Service names follow the EPTC staff memo of 03/12/2025 ("ERS Revenue Services
now available at Manzini & Mbabane Post Offices") plus the Ministry of
Commerce trading-licence fees now collected through ERS channels.

FEES ARE ILLUSTRATIVE for the academic demo. They are not official tariffs.
"""

# code, name, ministry, revenue head (ERS account), fee (SZL)
SERVICES = [
    ("MVL", "Motor Vehicle Licence", "Ministry of Public Works and Transport", "Motor Vehicle Fees", 450.00),
    ("MVP", "Penalties - Motor Vehicle Licence", "Ministry of Public Works and Transport", "Motor Vehicle Fees", 150.00),
    ("MVD", "Disposal of Motor Vehicle Fees", "Ministry of Public Works and Transport", "Motor Vehicle Fees", 100.00),
    ("MVO", "Change of Ownership Fees", "Ministry of Public Works and Transport", "Motor Vehicle Fees", 250.00),
    ("MVR", "Registration of New Motor Vehicle", "Ministry of Public Works and Transport", "Motor Vehicle Fees", 650.00),
    ("CRW", "Certificate of Roadworthiness", "Ministry of Public Works and Transport", "Motor Vehicle Fees", 200.00),
    ("DRL", "Drivers Licence", "Ministry of Public Works and Transport", "Motor Vehicle Fees", 300.00),
    ("MVA", "Arrears - Motor Vehicle Licence", "Ministry of Public Works and Transport", "Motor Vehicle Fees", 450.00),
    ("JUD", "Judicial Fines - Other", "Judiciary", "Fines and Forfeitures", 500.00),
    ("PAS", "International Passport", "Ministry of Home Affairs", "Civil Registration Fees", 350.00),
    ("VIS", "Visa Fees", "Ministry of Home Affairs", "Civil Registration Fees", 500.00),
    ("TRD", "Travel Document", "Ministry of Home Affairs", "Civil Registration Fees", 150.00),
    ("IDD", "Identification Documents (IDs)", "Ministry of Home Affairs", "Civil Registration Fees", 30.00),
    ("BMD", "BMD Certificates (Birth, Marriage, Death)", "Ministry of Home Affairs", "Civil Registration Fees", 50.00),
    ("TLA", "Trading Licence - Application", "Ministry of Commerce, Industry and Trade", "Trading Licence Fees", 300.00),
    ("TLR", "Trading Licence - Annual Renewal", "Ministry of Commerce, Industry and Trade", "Trading Licence Fees", 250.00),
    ("TLI", "Trading Licence - Inspection Fee", "Ministry of Commerce, Industry and Trade", "Trading Licence Fees", 100.00),
]
