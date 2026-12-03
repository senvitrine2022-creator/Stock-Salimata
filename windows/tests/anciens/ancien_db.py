import os, tempfile
os.environ["STOCK_SALIMATA_DIR"] = tempfile.mkdtemp()
from stock_db import *
db = Db()
db.add_product("P001","Riz 25 kg","Épicerie",14500,16500,30,10)
db.add_product("P004","Savon","Hygiène",300,450,100,20)
db.add_movement(ENTREE,"P001",20)
assert db.stock("P001")==50
try: db.add_movement(SORTIE,"P001",999); assert False
except StockError as e: print("OK erreur:",e)
n=db.create_invoice("Mme Diallo","77",[{"code":"P001","name":"Riz 25 kg","qty":5,"price":16500},{"code":"P004","name":"Savon","qty":2,"price":450}],0,50000)
print(n, db.stock("P001"), db.stock("P004"), db.next_number())
assert db.stock("P001")==45
db.pay_invoice(n,33400)
print(db.stats())
print(invoice_pdf(db,n))
try: db.delete_product("P001"); assert False
except StockError as e: print("OK",e)
print(db.backup())
try: db.create_invoice("x","",[{"code":"P004","name":"s","qty":500,"price":1}]); assert False
except StockError as e: print("OK",e)
print(num("1 234,5"))
