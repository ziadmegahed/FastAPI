from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Optional
from models import Product
from config import session, engine
import database_models
from sqlalchemy.orm import Session
import os
from dotenv import load_dotenv
from pathlib import Path

# LangChain imports
from langchain_community.document_loaders import JSONLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.vectorstores import Chroma
from langchain_community.embeddings import HuggingFaceEmbeddings
from langchain_groq import ChatGroq
from langchain_core.prompts import ChatPromptTemplate, SystemMessagePromptTemplate, HumanMessagePromptTemplate
from langchain_core.output_parsers import StrOutputParser
from langchain_core.runnables import RunnablePassthrough, RunnableLambda

# Load environment variables
load_dotenv()

# ==================== Pydantic Models for Chat ====================
class ChatMessage(BaseModel):
    id: str
    role: str
    content: str
    timestamp: str

class ChatRequest(BaseModel):
    message: str
    conversation_history: Optional[List[ChatMessage]] = []

class ChatResponse(BaseModel):
    response: str
    status: str
    error: Optional[str] = None

# ==================== Global RAG Variables ====================
rag_chain = None
vectorstore = None

def initialize_rag_system():
    """Initialize the LangChain RAG system for product queries"""
    global rag_chain, vectorstore
    
    try:
        # Get API key from environment
        groq_api_key = os.getenv("GROQ_API_KEY")
        if not groq_api_key:
            # Try loading from RAG_chatbot/.env
            rag_env_path = Path(__file__).parent / "RAG_chatbot" / ".env"
            if rag_env_path.exists():
                load_dotenv(rag_env_path)
                groq_api_key = os.getenv("GROQ_API_KEY")
        
        if not groq_api_key:
            print("⚠️ GROQ_API_KEY not found - RAG system will not be available")
            return
        
        # Load JSON file containing product data
        data_path = Path(__file__).parent / "RAG_chatbot" / "products.json"
        if not data_path.exists():
            print(f"⚠️ products.json not found at {data_path}")
            return
        
        loader = JSONLoader(
            file_path=str(data_path),
            jq_schema=".products[]",
            text_content=False
        )
        docs = loader.load()
        
        # Split documents for better retrieval
        text_splitter = RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=50)
        splits = text_splitter.split_documents(docs)
        
        # Create embeddings and vector store
        embeddings = HuggingFaceEmbeddings(
            model_name="sentence-transformers/all-MiniLM-L6-v2"
        )
        vectorstore = Chroma.from_documents(documents=splits, embedding=embeddings)
        retriever = vectorstore.as_retriever(search_kwargs={"k": 1})
        
        # Create prompt template for product assistant
        prompt_template = ChatPromptTemplate.from_messages([
            SystemMessagePromptTemplate.from_template(
               """
You are a helpful product assistant for an electronics store.

Respond in clean plain text WITHOUT markdown formatting (no #, *, or - symbols).

Use this format for products:

📱 Product Name (Product ID)
Price: $amount
Availability: In Stock (X units) or Out of Stock

🔍 Key Features:
  • feature one
  • feature two

For multiple products, number them:

📦 Available Products
1. Product Name (ID)
   Price: $amount
   Stock: X units

Be helpful and conversational. Answer questions based on the product information provided.
    """
            ),
            HumanMessagePromptTemplate.from_template("""
Here are the products from our database:
{context}

Customer Question: {question}

Please answer the customer's question based on the product information above.
""")
        ])
        
        # Initialize LLM with Groq
        llm = ChatGroq(
            model="llama-3.1-8b-instant",
            temperature=0.3,
            max_tokens=512,
            groq_api_key=groq_api_key
        )
        
        # Create RAG chain
        rag_chain = ({
            "context": RunnableLambda(lambda x: retriever.invoke(x["question"])),
            "question": RunnablePassthrough()
        } | prompt_template | llm | StrOutputParser())
        
        print("✅ Product RAG system initialized successfully!")
        
    except Exception as e:
        print(f"❌ Error initializing RAG system: {e}")
        raise e

# ==================== FastAPI App ====================
app = FastAPI(
    title="Telusko Trac API",
    description="Product Management API with AI-powered Chat Assistant",
    version="2.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:8080"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)

# Initialize RAG system on startup
@app.on_event("startup")
async def startup_event():
    """Initialize the RAG system when the app starts"""
    try:
        initialize_rag_system()
    except Exception as e:
        print(f"Warning: RAG system initialization failed: {e}")

database_models.Base.metadata.create_all(bind=engine)

@app.get("/")
def greet():
    return {
        "message": "Welcome to Telusko Trac API!",
        "version": "2.0.0",
        "endpoints": {
            "products": "/products",
            "chat": "/api/chat",
            "health": "/api/health"
        }
    }

# ==================== Chat API Endpoints ====================
@app.get("/api/health")
async def health_check():
    """Check the health status of the API and RAG system"""
    return {
        "status": "healthy",
        "rag_initialized": rag_chain is not None,
        "vectorstore_initialized": vectorstore is not None
    }

@app.post("/api/chat", response_model=ChatResponse)
async def chat_endpoint(request: ChatRequest):
    """
    Handle chat requests using the RAG system for product queries.
    
    The AI assistant uses retrieval-augmented generation to answer
    questions about products based on the product database.
    """
    try:
        if not rag_chain:
            return ChatResponse(
                response="I apologize, but the AI assistant is currently unavailable. "
                         "Please make sure the GROQ_API_KEY is configured and try again.",
                status="error",
                error="RAG system not initialized"
            )
        
        # Process the message through the RAG chain
        response_text = rag_chain.invoke({"question": request.message})
        
        return ChatResponse(
            response=response_text,
            status="success"
        )
        
    except Exception as e:
        print(f"Error processing chat request: {e}")
        return ChatResponse(
            response="I apologize, but I'm having trouble accessing product information right now. "
                     "Please try again in a moment, or contact our customer support team for immediate assistance.",
            status="error",
            error=str(e)
        )
products = [
    Product(id=1, name="Phone", description="A smartphone", price=699.99, quantity=50),
    Product(id=2, name="Laptop", description="A powerful laptop", price=999.99, quantity=30),
    Product(id=3, name="Pen", description="A blue ink pen", price=1.99, quantity=100),
    Product(id=4, name="Table", description="A wooden table", price=199.99, quantity=20),
]

def get_db():
    db = session()
    try:
        yield db
    finally:
        db.close()

def init_db():
    db = session()

    count = db.query(database_models.Product).count
    if count == 0:
        for product in products:
            db.add(database_models.Product(**product.model_dump()))

        db.commit()

init_db()


@app.get("/products")
def get_products(db: Session = Depends(get_db)):
    db_products = db.query(database_models.Product).all()
    return db_products


@app.get("/products/{id}")
def get_product_by_id(id: int, db: Session = Depends(get_db)):

    db_product = db.query(database_models.Product).filter(database_models.Product.id == id).first()
    if db_product:
            return db_product
        
    return {"error": "Product not found"}


@app.post("/products")
def add_product(product: Product, db: Session = Depends(get_db)):
    db.add(database_models.Product(**product.model_dump()))
    db.commit()
    return product


@app.put("/products/{id}")
def update_product(id: int, product: Product, db: Session = Depends(get_db)):
    db_product = db.query(database_models.Product).filter(database_models.Product.id == id).first()
    if db_product:
        db_product.name = product.name
        db_product.description = product.description
        db_product.price = product.price
        db_product.quantity = product.quantity
        db.commit()
        return "product updated successfully"
    else:
        return "Product not found"


@app.delete("/products/{id}")
def delete_product(id: int, db: Session = Depends(get_db)):
    db_product = db.query(database_models.Product).filter(database_models.Product.id == id).first()
    if db_product:
            db.delete(db_product)
            db.commit()
            return {"message": "Product deleted successfully"}
    else:
        return {"error": "Product not found"}
