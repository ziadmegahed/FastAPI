import os
from dotenv import load_dotenv
import json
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